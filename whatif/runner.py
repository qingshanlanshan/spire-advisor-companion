"""Batched model evaluation of (made-up) frames on the GPU, using the mod's own loader and tokenizer.

Mirrors ``AdvisorEngine.infer`` in the mod's ``server/infer.py``: ``encode_batch(sort=True)`` ->
optional PublicHistory -> ``collate_encoded`` -> forward under bf16 autocast. CycleBan is not run
(as in the mod's own card-reward pre-inference), so every action keeps a finite logit.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

log = logging.getLogger("whatif.runner")


@dataclass
class Eval:
    pwin: float
    value: float
    floors: float
    hp_pred: float | None
    logits: np.ndarray  # (n_actions,) raw action scores

    def probs(self) -> np.ndarray:
        z = self.logits - self.logits.max()
        e = np.exp(z)
        return e / e.sum()


class Runner:
    """Holds one GPU copy of the checkpoint the mod's server is using (reloaded when that changes)."""

    def __init__(self, link: Any, vocab_dir: Path, models_dir: Path, device: str = "auto",
                 max_batch: int = 256) -> None:
        import torch  # heavy; imported only when analysis is first used

        self.torch = torch
        self.link = link
        self.vocab_dir = Path(vocab_dir)
        self.models_dir = Path(models_dir)
        self.max_batch = max_batch
        import infer as mod_infer  # the mod's server/infer.py (server dir is on sys.path via ModLink)
        from spire.tokenize import batch_to

        self.mi = mod_infer
        self.batch_to = batch_to
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = torch.device(device)
        self.device_name = (torch.cuda.get_device_name(self.device) if self.device.type == "cuda" else "CPU")
        self.lock = threading.RLock()
        self.model: Any = None
        self.model_file = ""

    def model_for(self, model_file: str) -> Any:
        """The LoadedModel for a checkpoint file name (as reported in the mod's replies)."""
        with self.lock:
            return self._model_for(model_file)

    def _model_for(self, model_file: str) -> Any:
        if self.model is not None and model_file == self.model_file:
            return self.model
        path = self.models_dir / model_file
        if not path.is_file():
            hits = list(self.models_dir.rglob(model_file))
            if not hits:
                raise FileNotFoundError(f"model {model_file} not found in {self.models_dir}")
            path = hits[0]
        t0 = time.perf_counter()
        self.model = None
        if self.device.type == "cuda":
            self.torch.cuda.empty_cache()
        self.model = self.mi.load_model(path, device=self.device, weights="ema", rules_mode="ckpt",
                                        vocab_dir=self.vocab_dir)
        self.model_file = model_file
        log.info("loaded %s on %s in %.1fs", model_file, self.device, time.perf_counter() - t0)
        return self.model

    @property
    def uses_history(self) -> bool:
        return bool(self.model is not None and self.model.tok.config.public_history)

    def new_history(self) -> Any:
        from spire.history import PublicHistory

        return PublicHistory(self.model.tok.width)

    def evaluate(self, frames: Sequence[Any], histories: Sequence[Any] | None = None) -> list[Eval]:
        """Evaluate parsed frames; ``histories[i]`` is a PublicHistory to observe frame i with (or None)."""
        m = self.model
        if m is None:
            raise RuntimeError("no model loaded")
        torch = self.torch
        out: list[Eval | None] = [None] * len(frames)
        bf16 = self.mi._bf16_autocast_enabled(m.device)
        with self.lock:
            for s in range(0, len(frames), self.max_batch):
                chunk = list(frames[s : s + self.max_batch])
                enc = m.tok.encode_batch(chunk, sort=True)
                order = list(range(len(chunk))) if enc.order is None else [int(i) for i in enc.order]
                if histories is not None and m.tok.config.public_history:
                    for j, i in enumerate(order):
                        h = histories[s + i]
                        if h is not None:
                            enc.history[j] = h.observe(chunk[i])
                batch = m.tok.collate_encoded(enc, 0, len(chunk))
                with torch.inference_mode(), torch.autocast(m.device.type, dtype=torch.bfloat16, enabled=bf16):
                    res = m.net(self.batch_to(batch, m.device, non_blocking=False))
                m.raw_score_box[0] = None
                scores = res["logits"].float().reshape(len(chunk), -1).cpu().numpy()
                pwin = torch.sigmoid(res["pwin_logit"].float()).reshape(-1).cpu().numpy()
                value = res["value"].float().reshape(-1).cpu().numpy()
                floors = res["floors_pred"].float().reshape(-1).cpu().numpy() * float(m.floors_scale)
                hp = res["hp_pred"].float().reshape(-1).cpu().numpy() if "hp_pred" in res else None
                for j, i in enumerate(order):
                    f = chunk[i]
                    n_act = int(f.n_actions)
                    in_combat = bool(f.gvals[int(self.link.S.G.IN_COMBAT)])
                    out[s + i] = Eval(
                        pwin=_fin(pwin[j], 0.5), value=_fin(value[j], 0.0), floors=_fin(floors[j], 0.0),
                        hp_pred=_fin(hp[j], 0.0) if (hp is not None and in_combat) else None,
                        logits=np.nan_to_num(scores[j, :n_act].astype(np.float64), nan=-1e9, posinf=1e9, neginf=-1e9),
                    )
        return [e for e in out if e is not None]


def _fin(x: Any, default: float) -> float:
    v = float(x)
    return v if math.isfinite(v) else default

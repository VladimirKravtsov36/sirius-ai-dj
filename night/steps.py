"""Measure the actual Turbo decoder passes in the single-GPU worker."""
from contextlib import contextmanager
from unittest.mock import patch

@contextmanager
def step_trial(model, requested):
    if requested not in (4, 8, 12, 16, 20):
        raise ValueError(requested)
    counts = {'actual_steps': 0}
    original = model.generate_audio

    def generate(**kwargs):
        # The service caps Turbo at 8. Use the model's native shifted schedule.
        if kwargs.get('timesteps') is not None:
            raise ValueError('unexpected custom schedule')
        return original(**dict(kwargs, infer_steps=requested))

    def count(module, args):
        counts['actual_steps'] += 1

    hook = model.decoder.register_forward_pre_hook(count)
    try:
        with patch.object(model, 'generate_audio', generate):
            yield counts
        if counts['actual_steps'] != requested:
            raise RuntimeError(f"Expected {requested} passes, observed {counts['actual_steps']}")
    finally:
        hook.remove()

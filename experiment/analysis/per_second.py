"""Per-second metrics computed from one run's client log (plan/01 Definitions)."""

import numpy as np
import pandas as pd


def goodput_per_second(attempts: pd.DataFrame, seconds: int) -> np.ndarray:
    """Goodput per 1 s interval, for t = 0 … seconds − 1.

    Goodput = unique original requests that succeed: at least one attempt returned
    ok before that attempt's deadline, counted in the second of the (first) success.
    """
    ok = attempts[(attempts["outcome"] == "ok") & (attempts["end_ts"] < attempts["deadline_ts"])]
    first_success = ok.groupby("request_id")["end_ts"].min()
    seconds_of_success = np.floor(first_success.to_numpy()).astype(int)
    seconds_of_success = seconds_of_success[(seconds_of_success >= 0) & (seconds_of_success < seconds)]
    return np.bincount(seconds_of_success, minlength=seconds)

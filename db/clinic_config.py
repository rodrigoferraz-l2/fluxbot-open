"""Per-clinic configuration for FluxBot (open-source version).

The original deployment hardcoded one clinic's rules (50/50 productivity
split, 20% tax, payment 3 months after the competence month). This module
makes those rules explicit, versioned configuration instead of code.

Load order: ``config/clinic.yaml`` (if present) > environment variables >
built-in example defaults below. The defaults are *examples only* — set
your clinic's real values in ``config/clinic.yaml`` (copy from
``config/clinic.example.yaml``; the real file is git-ignored).
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ClinicConfig:
    """Business rules that vary per clinic."""

    clinic_name: str = "Clínica Exemplo"
    # Productivity is divided by this factor: 2.0 = 50% clinic / 50% doctor.
    split_factor: float = 2.0
    # Tax rate applied to the gross amount (e.g. 0.20 = 20%).
    tax_rate: float = 0.20
    # Months between the competence month and the payment month.
    payment_offset_months: int = 3
    # UUID of this clinic in the dashboard (FluxBoard) database.
    clinic_id: str = "00000000-0000-0000-0000-000000000000"


def _load_yaml(path: str) -> dict:
    try:
        import yaml  # type: ignore
    except ImportError:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}


def load_config(config_path: str | None = None) -> ClinicConfig:
    """Load the clinic config, falling back to env vars and then defaults."""
    path = config_path or os.environ.get(
        "CLINIC_CONFIG", os.path.join(os.path.dirname(__file__), "..", "config", "clinic.yaml")
    )
    data = _load_yaml(path)
    return ClinicConfig(
        clinic_name=data.get("clinic_name")
        or os.environ.get("CLINIC_NAME", ClinicConfig.clinic_name),
        split_factor=float(data.get("split_factor", os.environ.get("SPLIT_FACTOR", 2.0))),
        tax_rate=float(data.get("tax_rate", os.environ.get("TAX_RATE", 0.20))),
        payment_offset_months=int(
            data.get("payment_offset_months", os.environ.get("PAYMENT_OFFSET_MONTHS", 3))
        ),
        clinic_id=data.get("clinic_id") or os.environ.get("CLINIC_ID", ClinicConfig.clinic_id),
    )


# Default config for the example clinic (used by the test suite and the
# synthetic seed data). Production deployments must load their own config.
DEFAULT_CONFIG = ClinicConfig()

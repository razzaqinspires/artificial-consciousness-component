"""Interoception — bounded computational homeostasis and allostatic load."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict

from .config import ACConfig
from .util import clamp


def _relax_exact(current: float, equilibrium: float, rate: float, dt: float) -> float:
    """Exact solution of dx/dt = rate * (equilibrium - x) over constant dt."""
    if dt <= 0.0:
        return current
    return equilibrium + (current - equilibrium) * math.exp(-rate * dt)


@dataclass
class Interoception:
    """Tracks normalized computational state and allostatic strain proxies.

    These state variables are software-model signals, not biological measurements.
    """

    energy: float = 0.85
    thermal_load: float = 0.20
    memory_pressure: float = 0.15
    social_battery: float = 0.70
    allostatic_load: float = 0.15

    def update(
        self,
        config: ACConfig,
        dt: float = 1.0,
        cognitive_effort: float = 0.2,
        social_interaction: float = 0.0,
        memory_count: int = 0,
    ) -> Dict[str, float]:
        """Advance state with exact linear relaxation and bounded strain tracking.

        For constant effort during an update, energy, thermal load and social
        battery follow closed-form solutions of their linear ODEs. Allostatic
        load remains a one-second bounded tracking update because its input
        includes absolute-value and threshold nonlinearities.
        """
        delta = float(dt)
        if not math.isfinite(delta) or delta < 0.0 or delta > 300.0:
            raise ValueError("dt must be finite and within 0..300 seconds")

        effort = clamp(cognitive_effort)
        # Social interaction is a single impulse per update, never per substep.
        self.social_battery = clamp(self.social_battery + 0.03 * float(social_interaction))
        self.memory_pressure = clamp(min(1.0, memory_count / 2500.0))

        # Preserve the existing one-second cadence for nonlinear allostatic
        # tracking while making each linear state transition subdivision-exact.
        substeps = max(1, math.ceil(delta))
        step_dt = delta / substeps
        energy_equilibrium = config.energy_setpoint - 0.03 * effort
        thermal_equilibrium = config.thermal_setpoint + 0.075 * effort

        for _ in range(substeps):
            self.energy = clamp(
                _relax_exact(self.energy, energy_equilibrium, 0.005, step_dt)
            )
            self.thermal_load = clamp(
                _relax_exact(self.thermal_load, thermal_equilibrium, 0.04, step_dt)
            )
            self.social_battery = clamp(
                _relax_exact(self.social_battery, config.social_setpoint, 0.005, step_dt)
            )

            e_err = abs(config.energy_setpoint - self.energy)
            t_err = max(0.0, self.thermal_load - config.thermal_setpoint)
            m_err = max(0.0, self.memory_pressure - 0.65)
            instant_strain = clamp(0.45 * e_err + 0.35 * t_err + 0.20 * m_err)
            self.allostatic_load = clamp(
                self.allostatic_load
                + 0.10 * (instant_strain - self.allostatic_load) * step_dt
            )

        return self.drives(config)

    def drives(self, config: ACConfig) -> Dict[str, float]:
        """Return normalized homeostatic motivational drives."""
        return {
            "rest_drive": round(clamp((1.0 - self.energy) * 0.7 + self.allostatic_load * 0.3), 4),
            "cool_drive": round(clamp(max(0.0, self.thermal_load - config.thermal_setpoint) * 1.4), 4),
            "consolidate_drive": round(clamp(self.memory_pressure * 0.8 + self.allostatic_load * 0.2), 4),
            "engage_drive": round(clamp(self.energy * 0.6 + (1.0 - self.allostatic_load) * 0.4), 4),
        }

    def recover_during_sleep(self, quality: float = 0.8) -> None:
        """Apply bounded recovery after synthetic memory consolidation."""
        q = clamp(quality)
        self.energy = clamp(self.energy + 0.28 * q)
        self.thermal_load = clamp(self.thermal_load * (1.0 - 0.35 * q))
        self.allostatic_load = clamp(self.allostatic_load * (1.0 - 0.45 * q))

    def to_dict(self) -> Dict[str, Any]:
        return {k: round(v, 4) for k, v in asdict(self).items()}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Interoception":
        valid = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: float(v) for k, v in data.items() if k in valid})

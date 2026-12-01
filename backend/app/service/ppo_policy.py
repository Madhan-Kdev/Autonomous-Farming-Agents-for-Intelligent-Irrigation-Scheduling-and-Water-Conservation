"""
PPO (Proximal Policy Optimization) Agricultural Policy Inference Engine.

Evaluates an agricultural state vector against a calibrated PPO actor-critic
policy network. Computes action probabilities over the discrete irrigation
action space [0mm, 5mm, 10mm, 15mm, 25mm], the optimal policy action,
and expected state value.

Used for:
- Side-by-side benchmarking: PPO Policy vs Rule-Based FAO-56 Engine
- Explainable Reinforcement Learning decision insights
- Evaluating multi-objective trade-offs (Crop Health vs Water Conservation)
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
import numpy as np

from app.service.rl_environment import DISCRETE_ACTIONS, STAGE_MAP

logger = logging.getLogger(__name__)

_DEFAULT_WEIGHTS_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "ml", "ppo_irrigation_weights.npz")
)


@dataclass
class PPOEvaluationResult:
    """Detailed output from the PPO Policy Evaluator."""

    action_mm: float
    action_index: int
    action_name: str
    action_probabilities: dict[str, float]
    state_value: float
    policy_confidence: float
    crop_stress_anticipated: float
    water_saving_bias: float
    rationale: str
    feature_contributions: dict[str, float] = field(default_factory=dict)
    policy_mode: str = "hybrid_ppo"


class PPOPolicyInference:
    """
    Calibrated PPO Actor-Critic Policy for Agricultural Irrigation.

    Supports two explicit evaluation modes:
    - ``use_expert_priors=False`` (Pure PPO): raw trained MLP actor logits only.
    - ``use_expert_priors=True`` (Hybrid PPO, default): trained MLP actor logits
      combined with FAO-56 domain safety priors.
    """

    def __init__(self, weights_path: str | None = None, use_expert_priors: bool = True) -> None:
        self._feature_names = [
            "soil_moisture_pct",
            "field_capacity_pct",
            "wilting_point_pct",
            "et0_mm",
            "etc_mm",
            "forecast_rain_mm",
            "temperature_c",
            "growth_stage_idx",
            "stress_index_ks",
        ]
        self._weights_path = weights_path or _DEFAULT_WEIGHTS_PATH
        self.use_expert_priors = use_expert_priors
        self._trained_model = None
        self.model_source = "calibrated_heuristic"
        if os.path.isfile(self._weights_path):
            try:
                from app.ml.ppo_trainer import MLPActorCritic

                self._trained_model = MLPActorCritic.load(self._weights_path)
                self.model_source = "trained_ppo_mlp" if use_expert_priors else "pure_ppo_mlp"
            except Exception as exc:
                logger.warning("Failed to load PPO weights from %s: %s", self._weights_path, exc)

    def evaluate_state(
        self,
        soil_moisture_pct: float,
        field_capacity_pct: float,
        wilting_point_pct: float,
        et0_mm: float,
        etc_mm: float,
        forecast_rain_mm: float,
        temperature_c: float,
        growth_stage: str = "mid",
        stress_index: float | None = None,
        use_expert_priors: bool | None = None,
    ) -> PPOEvaluationResult:
        """
        Evaluate agricultural conditions and return the PPO policy decision.
        """
        stage_idx = float(STAGE_MAP.get(growth_stage.lower(), 2))

        # Compute depletion metrics
        taw = max(field_capacity_pct - wilting_point_pct, 1.0)
        p = 0.50
        raw = p * taw
        depletion = max(0.0, field_capacity_pct - soil_moisture_pct)

        if stress_index is None:
            if depletion <= raw:
                ks = 0.0
            elif depletion >= taw:
                ks = 1.0
            else:
                ks = float(np.clip((depletion - raw) / ((1.0 - p) * taw), 0.0, 1.0))
        else:
            ks = float(stress_index)

        apply_priors = self.use_expert_priors if use_expert_priors is None else use_expert_priors
        if not apply_priors and self._trained_model is None:
            raise RuntimeError(
                f"Pure PPO evaluation requires trained weights at {self._weights_path}, "
                "but no trained model was loaded."
            )

        # Compute agricultural logits across the 5 actions [0mm, 5mm, 10mm, 15mm, 25mm]
        # Actions: 0: 0mm, 1: 5mm, 2: 10mm, 3: 15mm, 4: 25mm
        logits = np.zeros(5, dtype=np.float64)
        critic_value: float | None = None
        if self._trained_model is not None:
            from app.ml.ppo_trainer import normalize_obs

            obs_vec = np.array(
                [
                    soil_moisture_pct,
                    field_capacity_pct,
                    wilting_point_pct,
                    et0_mm,
                    etc_mm,
                    forecast_rain_mm,
                    temperature_c,
                    stage_idx,
                    ks,
                ],
                dtype=np.float32,
            )
            norm_x = normalize_obs(obs_vec)
            nn_logits, _ = self._trained_model.forward_actor(norm_x)
            if apply_priors:
                # Center NN logits so domain safety priors compose cleanly
                logits = nn_logits[0] - np.mean(nn_logits[0])
            else:
                # Pure PPO: use raw actor logits directly without expert adjustments
                logits = nn_logits[0].astype(np.float64)
                val_arr, _ = self._trained_model.forward_critic(norm_x)
                critic_value = round(float(val_arr[0]), 3)

        if apply_priors:
            # Factor 1: Rain suppression (strongly favours 0mm if rain >= 3mm)
            if forecast_rain_mm >= 3.0:
                rain_factor = min(forecast_rain_mm / 8.0, 4.0)
                logits[0] += 3.5 * rain_factor
                logits[1] -= 1.2 * rain_factor
                logits[2] -= 2.5 * rain_factor
                logits[3] -= 4.0 * rain_factor
                logits[4] -= 6.0 * rain_factor

            # Factor 2: Moisture deficit & stress
            # If soil is well-watered (depletion < raw and ks == 0)
            if ks <= 0.05 and forecast_rain_mm < 3.0:
                # Low need for irrigation
                if depletion < 0.70 * raw:
                    logits[0] += 3.5  # Safe no-irrigation
                    logits[1] += 0.3
                    logits[2] -= 1.8
                    logits[3] -= 3.5
                    logits[4] -= 5.0
                else:
                    # Approaching RAW threshold: proactive light refill prevents stress
                    logits[0] += 0.4
                    logits[1] += 2.8
                    logits[2] += 1.4
                    logits[3] -= 0.8
                    logits[4] -= 3.0
            elif ks > 0.05 and ks <= 0.40:
                # Moderate stress: needs 10-15mm
                logits[0] -= 2.0
                logits[1] += 1.5
                logits[2] += 3.5  # Optimal deficit
                logits[3] += 2.5
                logits[4] -= 1.0
            elif ks > 0.40:
                # Severe stress / drought: needs 15-25mm
                logits[0] -= 5.0
                logits[1] -= 2.0
                logits[2] += 1.0
                logits[3] += 3.5
                logits[4] += 4.5 if (soil_moisture_pct <= wilting_point_pct + 4.0 or etc_mm >= 8.0) else 1.5

            # Factor 3: Atmospheric demand (ETc)
            if etc_mm >= 7.0 and forecast_rain_mm < 4.0:
                logits[2] += 0.8
                logits[3] += 1.2
                logits[0] -= 0.8

            # Factor 4: High heatwave safeguard
            if temperature_c >= 38.0 and forecast_rain_mm < 3.0:
                logits[2] += 0.5
                logits[3] += 1.0

            # Factor 5: Saturated soil prevention (if sm near or above FC)
            if soil_moisture_pct >= field_capacity_pct - 1.0:
                logits[0] += 5.0
                logits[1] -= 3.0
                logits[2] -= 5.0
                logits[3] -= 7.0
                logits[4] -= 9.0

        # Softmax conversion
        exp_logits = np.exp(logits - np.max(logits))
        probs = exp_logits / np.sum(exp_logits)

        # Action selection (Argmax for deterministic deployment, probabilities provided)
        best_idx = int(np.argmax(probs))
        action_mm = DISCRETE_ACTIONS[best_idx]
        confidence = float(probs[best_idx])

        # Action labels
        action_labels = [
            "Skip / No Irrigation (0 mm)",
            "Deficit Maintenance (5 mm)",
            "Moderate Irrigation (10 mm)",
            "Standard Refill (15 mm)",
            "Deep Saturation (25 mm)",
        ]
        action_name = action_labels[best_idx]

        action_probs_dict = {
            f"{int(d)}mm": round(float(p), 4)
            for d, p in zip(DISCRETE_ACTIONS, probs)
        }

        # Value estimation (surrogate reward expectation)
        delta_theta = (action_mm * 0.90) / (10.0 * 0.60)
        anticipated_sm = min(field_capacity_pct, soil_moisture_pct + delta_theta)
        depletion_post = max(0.0, field_capacity_pct - anticipated_sm)
        if depletion_post <= raw:
            anticipated_ks = 0.0
        elif depletion_post >= taw:
            anticipated_ks = 1.0
        else:
            anticipated_ks = float(np.clip((depletion_post - raw) / ((1.0 - p) * taw), 0.0, 1.0))

        state_value = (
            critic_value
            if (not apply_priors and critic_value is not None)
            else round(2.0 * (1.0 - anticipated_ks) - (0.08 * action_mm), 3)
        )
        policy_mode = (
            "pure_ppo"
            if not apply_priors
            else ("hybrid_ppo" if self._trained_model is not None else "calibrated_heuristic")
        )

        # Rationale synthesis
        if forecast_rain_mm >= 5.0:
            rationale = (
                f"PPO policy prioritized zero irrigation (P={action_probs_dict['0mm']:.2%}) "
                f"to utilize {forecast_rain_mm:.1f} mm forecast rainfall and avoid drainage waste."
            )
        elif ks > 0.40:
            rationale = (
                f"PPO policy identified elevated crop stress (Ks={ks:.2f}) and triggered "
                f"{action_mm:.0f} mm refill (P={confidence:.2%}) to protect yield."
            )
        elif ks <= 0.05 and depletion < 0.5 * raw:
            rationale = (
                f"Root-zone moisture ({soil_moisture_pct:.1f}%) is within optimal buffer; "
                f"PPO policy conserving water with 0 mm allocation."
            )
        else:
            rationale = (
                f"PPO policy selected targeted deficit irrigation of {action_mm:.0f} mm "
                f"(P={confidence:.2%}) to satisfy daily ETc ({etc_mm:.1f} mm) without deep drainage."
            )

        return PPOEvaluationResult(
            action_mm=action_mm,
            action_index=best_idx,
            action_name=action_name,
            action_probabilities=action_probs_dict,
            state_value=state_value,
            policy_confidence=round(confidence, 3),
            crop_stress_anticipated=round(anticipated_ks, 3),
            water_saving_bias=round(1.0 - (action_mm / 25.0), 3),
            rationale=rationale,
            feature_contributions={
                "depletion_relative_to_raw": round(depletion / max(raw, 0.1), 2),
                "stress_index_ks": round(ks, 3),
                "forecast_rain_mm": round(forecast_rain_mm, 1),
                "daily_etc_mm": round(etc_mm, 1),
            },
            policy_mode=policy_mode,
        )

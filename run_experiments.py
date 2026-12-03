"""Script de Experimentación Automatizada (Fase 3 - Plan de Experimentación SVRAI).

Ejecuta los escenarios comparativos definidos en la propuesta y genera una tabla
consolidada lista para incluir en la memoria/informe final:
  1. Escenario Base (MVP): 4 Agentes Reactivos (simétrico, línea base 25%/agente).
  2. Escenario Fase 2 (1 BDI vs 3 Reactivos): evaluación del cálculo de utilidad + creencias.
  3. Escenario Fase 3 (1 Maquiavélico vs 3 Reactivos): evaluación del bloqueo maquiavélico.
  4. Escenario Fase 3 (2 Maquiavélicos vs 2 Reactivos): coordinación implícita anti-líder.
  5. Duelo Directo (2 Maquiavélicos vs 2 BDI): impacto aislado de la Teoría de Juegos.

Uso desde `proyecto/`:
    python run_experiments.py --games 40 --seed 42
"""

from __future__ import annotations

import argparse

from run_mvp import build_agents
from svrai_catan.environment import CatanSimulationEnvironment
from svrai_catan.metrics import TournamentSummary


SCENARIOS: list[tuple[str, str]] = [
    ("mvp", "1. Baseline Simétrico (4 Reactivos - Fase 1 MVP)"),
    ("1bdi", "2. Asimétrico Fase 2 (1 BDI vs 3 Reactivos)"),
    ("1maq", "3. Asimétrico Fase 3 (1 Maquiavélico vs 3 Reactivos)"),
    ("fase3", "4. Parejas Fase 3 (2 Maquiavélicos vs 2 Reactivos)"),
    ("maq_vs_bdi", "5. Duelo Directo (2 Maquiavélicos Fase 3 vs 2 BDI Fase 2)"),
]


def run_scenario(mode: str, num_games: int, base_seed: int) -> TournamentSummary:
    summary = TournamentSummary()
    for i in range(num_games):
        agents = build_agents(mode)
        shift = i % 4
        agents = agents[shift:] + agents[:shift]
        env = CatanSimulationEnvironment(
            agents=agents,
            max_points=10,
            max_rounds=250,
            seed=base_seed + i,
            verbose=False,
        )
        summary.games.append(env.run_game(game_id=i + 1))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ejecutor del Plan de Experimentación Completo SVRAI"
    )
    parser.add_argument("--games", type=int, default=40, help="Partidas por escenario (defecto: 40)")
    parser.add_argument("--seed", type=int, default=42, help="Semilla inicial (defecto: 42)")
    args = parser.parse_args()

    print("=" * 78)
    print(f" PLAN DE EXPERIMENTACIÓN SVRAI ({args.games} partidas por escenario | Semilla: {args.seed})")
    print("=" * 78)

    for mode, title in SCENARIOS:
        print(f"\n>>> Ejecutando {title}...")
        summary = run_scenario(mode, args.games, args.seed)
        print(summary.format_report())


if __name__ == "__main__":
    main()

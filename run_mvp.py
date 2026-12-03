"""Punto de entrada por consola para ejecutar y verificar el proyecto SVRAI (Fases 1, 2 y 3).

Ejemplos de uso desde la carpeta `proyecto/`:
    python run_mvp.py                             # 1 partida Fase 3 (1 Maquiavélico vs 3 Reactivos)
    python run_mvp.py --mode 1maq --games 50      # Torneo Fase 3 (1 Maquiavélico vs 3 Reactivos)
    python run_mvp.py --mode fase3 --games 50     # Torneo Fase 3 (2 Maquiavélicos vs 2 Reactivos)
    python run_mvp.py --mode maq_vs_bdi --games 50 # Duelo Fase 3 (Maquiavélico) vs Fase 2 (BDI)
    python run_mvp.py --mode 1bdi --games 50      # Torneo Fase 2 (1 BDI vs 3 Reactivos)
    python run_mvp.py --mode mvp --games 20       # Torneo Fase 1 MVP (4 Reactivos)
"""

from __future__ import annotations

import argparse

from svrai_catan.agents import (
    BaseAgent,
    BDIAgent,
    MachiavellianBDIAgent,
    ReactiveHeuristicAgent,
)
from svrai_catan.environment import CatanSimulationEnvironment
from svrai_catan.metrics import TournamentSummary


def build_agents(mode: str = "1maq") -> list[BaseAgent]:
    """Instancia los 4 agentes según la configuración experimental elegida."""
    if mode == "mvp":
        return [
            ReactiveHeuristicAgent(name="Reactivo_1"),
            ReactiveHeuristicAgent(name="Reactivo_2"),
            ReactiveHeuristicAgent(name="Reactivo_3"),
            ReactiveHeuristicAgent(name="Reactivo_4"),
        ]
    if mode == "1bdi":
        return [
            BDIAgent(name="BDI_1"),
            ReactiveHeuristicAgent(name="Reactivo_1"),
            ReactiveHeuristicAgent(name="Reactivo_2"),
            ReactiveHeuristicAgent(name="Reactivo_3"),
        ]
    if mode == "fase2":
        return [
            BDIAgent(name="BDI_1"),
            ReactiveHeuristicAgent(name="Reactivo_1"),
            BDIAgent(name="BDI_2"),
            ReactiveHeuristicAgent(name="Reactivo_2"),
        ]
    if mode == "fase3":
        return [
            MachiavellianBDIAgent(name="Maquiavelico_1"),
            ReactiveHeuristicAgent(name="Reactivo_1"),
            MachiavellianBDIAgent(name="Maquiavelico_2"),
            ReactiveHeuristicAgent(name="Reactivo_2"),
        ]
    if mode == "maq_vs_bdi":
        return [
            MachiavellianBDIAgent(name="Maquiavelico_1"),
            BDIAgent(name="BDI_1"),
            MachiavellianBDIAgent(name="Maquiavelico_2"),
            BDIAgent(name="BDI_2"),
        ]
    # Por defecto ("1maq"): 1 Agente Inteligente Maquiavélico (Fase 3) vs 3 Reactivos
    return [
        MachiavellianBDIAgent(name="Maquiavelico_1"),
        ReactiveHeuristicAgent(name="Reactivo_1"),
        ReactiveHeuristicAgent(name="Reactivo_2"),
        ReactiveHeuristicAgent(name="Reactivo_3"),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulador Multi-Agente sobre Catán - SVRAI (Fases 1, 2 y 3)"
    )
    parser.add_argument(
        "--mode",
        choices=["1maq", "fase3", "maq_vs_bdi", "1bdi", "fase2", "mvp"],
        default="1maq",
        help=(
            "Configuración experimental: "
            "'1maq' (1 Maquiavélico vs 3 Reactivos), "
            "'fase3' (2 Maquiavélicos vs 2 Reactivos), "
            "'maq_vs_bdi' (2 Maquiavélicos vs 2 BDI), "
            "'1bdi' (1 BDI vs 3 Reactivos), "
            "'fase2' (2 BDI vs 2 Reactivos), "
            "'mvp' (4 Reactivos)."
        ),
    )
    parser.add_argument(
        "--games",
        type=int,
        default=1,
        help="Número de partidas a simular (por defecto: 1).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Semilla base para reproducibilidad experimental (por defecto: 42).",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=250,
        help="Límite máximo de rondas por partida (por defecto: 250).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Desactiva la traza paso a paso incluso cuando se ejecuta 1 sola partida.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Fuerza mostrar la traza paso a paso por consola.",
    )
    args = parser.parse_args()

    show_trace = args.verbose or (args.games == 1 and not args.quiet)
    summary = TournamentSummary()

    for i in range(args.games):
        game_seed = (args.seed + i) if args.seed is not None else None
        agents = build_agents(args.mode)
        # Rotar el orden de asiento en torneos de varias partidas para eliminar sesgo de salida
        if args.games > 1:
            shift = i % 4
            agents = agents[shift:] + agents[:shift]

        env = CatanSimulationEnvironment(
            agents=agents,
            max_points=10,
            max_rounds=args.max_rounds,
            seed=game_seed,
            verbose=show_trace,
        )
        metrics = env.run_game(game_id=i + 1)
        summary.games.append(metrics)

    print("\n" + summary.format_report())


if __name__ == "__main__":
    main()

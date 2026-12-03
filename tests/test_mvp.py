"""Suite de pruebas automatizadas de verificación para la Fase 1 (MVP SVRAI).

Ejecución desde la carpeta `proyecto/`:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from svrai_catan.agents import (
    BDIAgent,
    MachiavellianBDIAgent,
    ReactiveHeuristicAgent,
)
from svrai_catan.environment import CatanSimulationEnvironment
from svrai_catan.ontology import (
    ACLMessage,
    ActionType,
    GamePhase,
    Performative,
    TradeOffer,
)


def _make_four_agents() -> list[ReactiveHeuristicAgent]:
    return [ReactiveHeuristicAgent(f"Agente_{i}") for i in range(1, 5)]


class TestCatanMVP(unittest.TestCase):
    """Pruebas de integración con `catan-rl`, información imperfecta, bucle PDA y comercio."""

    def test_board_initialization_headless(self) -> None:
        """Verifica que `catan-rl` inicializa 19 hexágonos y 54 vértices sin GUI."""
        env = CatanSimulationEnvironment(_make_four_agents(), seed=7)
        self.assertEqual(len(env.board.hexTileDict), 19)
        self.assertEqual(len(env.board.boardGraph), 54)
        robber_hexes = [h for h in env.board.hexTileDict.values() if h.robber]
        self.assertEqual(len(robber_hexes), 1)
        self.assertEqual(robber_hexes[0].resource.type, "DESERT")

    def test_imperfect_information_and_no_shared_memory(self) -> None:
        """Garantiza que `Percept` oculta manos rivales y puntos de victoria secretos."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=11)
        env._run_initial_setup_phase()

        # Asignar recursos conocidos y 1 carta oculta de PV a Agente_2
        eng_p2 = env.engine_players["Agente_2"]
        eng_p2.resources = {"ORE": 3, "BRICK": 0, "WHEAT": 2, "WOOD": 0, "SHEEP": 1}
        eng_p2.devCards["VP"] = 1
        eng_p2.victoryPoints += 1
        env._sync_visible_vp(eng_p2)

        percept_p1 = env.build_percept("Agente_1", GamePhase.TURN_PLAY)
        pub_p2 = percept_p1.public_players["Agente_2"]

        # Agente_1 solo ve el total de cartas (6) y los PV visibles (2, no 3)
        self.assertEqual(pub_p2.total_resource_cards, 6)
        self.assertEqual(pub_p2.visible_victory_points, 2)
        self.assertFalse(hasattr(pub_p2, "resources"))

        # Mutar el diccionario de la propia percepción no altera el estado real del motor
        original_wood = env.engine_players["Agente_1"].resources["WOOD"]
        percept_p1.self_state.resources["WOOD"] = 999
        self.assertEqual(env.engine_players["Agente_1"].resources["WOOD"], original_wood)

    def test_reactive_trade_accepts_1x1_even_when_sender_near_victory(self) -> None:
        """Verifica el requisito del MVP: comercio 1x1 reactivo sin bloquear al líder."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=21)
        env._run_initial_setup_phase()

        # Agente_1 va ganando con 9 PV visibles
        eng_p1 = env.engine_players["Agente_1"]
        eng_p1.victoryPoints = 9
        env._sync_visible_vp(eng_p1)

        # Agente_2 no tiene ORE (0) y le sobra WOOD (2) -> acepta de forma reactiva
        eng_p2 = env.engine_players["Agente_2"]
        eng_p2.resources = {"ORE": 0, "WHEAT": 2, "WOOD": 2, "BRICK": 1, "SHEEP": 1}

        cfp = ACLMessage(
            msg_id=1,
            performative=Performative.CFP,
            sender="Agente_1",
            receiver="Agente_2",
            content=TradeOffer(
                give_resource="ORE",
                give_amount=1,
                want_resource="WOOD",
                want_amount=1,
            ),
            conversation_id=1,
        )
        percept_p2 = env.build_percept("Agente_2", GamePhase.TURN_PLAY)
        accepted, _ = agents[1].evaluate_trade_cfp(cfp, percept_p2)
        self.assertTrue(
            accepted,
            "El agente reactivo del MVP debe aceptar un 1x1 beneficioso sin mirar PV rivales.",
        )

    def test_trade_channel_message_protocol(self) -> None:
        """Comprueba la secuencia CFP -> PROPOSE/REFUSE -> ACCEPT_PROPOSAL y el trueque real."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=33)
        env._run_initial_setup_phase()

        # Agente_1 ofrece 1 ORE pidiendo 1 SHEEP
        env.engine_players["Agente_1"].resources = {
            "ORE": 2, "BRICK": 1, "WOOD": 1, "WHEAT": 1, "SHEEP": 0
        }
        # Agente_3 no tiene ORE (0) y le sobra SHEEP (2) -> aceptará
        env.engine_players["Agente_3"].resources = {
            "ORE": 0, "WHEAT": 2, "SHEEP": 2, "BRICK": 1, "WOOD": 1
        }
        # Agentes 2 y 4 sin SHEEP -> rechazarán
        env.engine_players["Agente_2"].resources = {
            "ORE": 0, "WHEAT": 0, "SHEEP": 0, "BRICK": 0, "WOOD": 0
        }
        env.engine_players["Agente_4"].resources = {
            "ORE": 0, "WHEAT": 0, "SHEEP": 0, "BRICK": 0, "WOOD": 0
        }

        resolution = env.trade_channel.run_trade_negotiation(
            initiator=agents[0],
            contractors=agents[1:],
            offer=TradeOffer("ORE", 1, "SHEEP", 1),
            turn_number=1,
            percept_provider=lambda name: env.build_percept(name, GamePhase.TURN_PLAY),
        )

        self.assertTrue(resolution.accepted)
        self.assertEqual(resolution.partner, "Agente_3")
        # 3 CFP + 3 respuestas (1 PROPOSE, 2 REFUSE) + 1 ACCEPT_PROPOSAL = 7 mensajes
        self.assertEqual(len(resolution.messages), 7)

    def test_seven_roll_discard_rule(self) -> None:
        """Comprueba que con >7 cartas al salir un 7 se descarta exactamente la mitad."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=15)
        env._run_initial_setup_phase()

        # Dar 10 cartas a Agente_2 -> debe descartar 5
        env.engine_players["Agente_2"].resources = {
            "BRICK": 4, "WOOD": 3, "WHEAT": 1, "SHEEP": 1, "ORE": 1
        }
        from svrai_catan.metrics import AgentGameStats, GameMetrics

        metrics = GameMetrics(
            game_id=1,
            seed=15,
            winner=None,
            winner_type=None,
            per_agent={a.name: AgentGameStats(a.name, a.agent_type) for a in agents},
        )
        env._handle_seven_roll(agents[0], metrics)
        self.assertEqual(metrics.per_agent["Agente_2"].cards_discarded_to_robber, 5)

    def test_full_game_reaches_victory(self) -> None:
        """Ejecuta una partida completa de 4 agentes y verifica que concluye en >= 10 PV."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=42, verbose=False)
        metrics = env.run_game(game_id=1)

        self.assertIsNotNone(metrics.winner)
        winner_vp = metrics.per_agent[metrics.winner].final_victory_points  # type: ignore[index]
        self.assertGreaterEqual(winner_vp, 10)
        self.assertGreater(metrics.proposals_initiated, 0)
        self.assertGreater(metrics.total_messages, 0)

    def test_pda_step_cycle(self) -> None:
        """Verifica explícitamente el ciclo percibir -> decidir -> acción en `BaseAgent.step`."""
        agents = _make_four_agents()
        env = CatanSimulationEnvironment(agents, seed=5)
        percept = env.build_percept("Agente_1", GamePhase.SETUP_SETTLEMENT)
        action = agents[0].step(percept)
        self.assertEqual(action.action_type, ActionType.BUILD_SETTLEMENT)
        self.assertIn(action.vertex, percept.legal_moves.settlements)

    def test_bdi_resource_valuation_and_beliefs(self) -> None:
        """Verifica que `BDIAgent` rastrea creencias y valora más lo que necesita y escasea."""
        bdi = BDIAgent("BDI_1")
        others = [ReactiveHeuristicAgent(f"R_{i}") for i in range(1, 4)]
        env = CatanSimulationEnvironment([bdi, *others], seed=19)
        env._run_initial_setup_phase()

        # Configurar un estado conocido: BDI_1 busca CIUDAD (le falta ORE, le sobra WOOD)
        eng_bdi = env.engine_players["BDI_1"]
        eng_bdi.resources = {"ORE": 2, "WHEAT": 2, "WOOD": 3, "BRICK": 0, "SHEEP": 0}

        # Simular producción pública donde los rivales acumulan mucha WOOD y ningún ORE
        env._record_event("RESOURCES_PRODUCED", "R_1", {"resources": {"WOOD": 4}})
        env.engine_players["R_1"].resources["WOOD"] += 4

        percept = env.build_percept("BDI_1", GamePhase.TURN_PLAY)
        bdi.perceive(percept)

        self.assertEqual(bdi.intencion_actual, "CITY")
        self.assertGreater(bdi.creencias_manos_rivales["R_1"]["WOOD"], 0.0)

        val_ore = bdi.calcular_valor_recurso("ORE", percept)
        val_wheat = bdi.calcular_valor_recurso("WHEAT", percept)
        val_wood = bdi.calcular_valor_recurso("WOOD", percept)

        # ORE (le falta 1 y es escaso) > WHEAT (reservado para ciudad) > WOOD (excedente y abundante)
        self.assertGreater(val_ore, val_wheat)
        self.assertGreater(val_wheat, val_wood)

        # En Contract Net: BDI rechaza cambiar WHEAT (reservado) por WOOD (bajo valor)
        cfp_malo = ACLMessage(
            msg_id=1,
            performative=Performative.CFP,
            sender="R_1",
            receiver="BDI_1",
            content=TradeOffer("WOOD", 1, "WHEAT", 1),
            conversation_id=1,
        )
        acepta_malo, _ = bdi.evaluate_trade_cfp(cfp_malo, percept)
        self.assertFalse(acepta_malo)

        # Pero BDI acepta encantado cambiar WOOD (bajo valor) por ORE (alto valor)
        cfp_bueno = ACLMessage(
            msg_id=2,
            performative=Performative.CFP,
            sender="R_1",
            receiver="BDI_1",
            content=TradeOffer("ORE", 1, "WOOD", 1),
            conversation_id=2,
        )
        acepta_bueno, utilidad = bdi.evaluate_trade_cfp(cfp_bueno, percept)
        self.assertTrue(acepta_bueno)
        self.assertIsNotNone(utilidad)
        self.assertGreater(utilidad, 1.5)  # type: ignore[arg-type]

    def test_machiavellian_agent_blocks_leader_near_10_vp(self) -> None:
        """Verifica (Fase 3) que `MachiavellianBDIAgent` bloquea trueques con rivales en >= 8 PV."""
        maq = MachiavellianBDIAgent("Maquiavelico_1")
        others = [ReactiveHeuristicAgent(f"R_{i}") for i in range(1, 4)]
        env = CatanSimulationEnvironment([maq, *others], seed=29)
        env._run_initial_setup_phase()

        # Maquiavelico_1 necesita ORE para ciudad y le sobra WOOD
        eng_maq = env.engine_players["Maquiavelico_1"]
        eng_maq.resources = {"ORE": 2, "WHEAT": 2, "WOOD": 3, "BRICK": 0, "SHEEP": 0}

        # R_1 tiene 9 PV visibles (a punto de ganar); R_2 tiene solo 3 PV visibles
        env.engine_players["R_1"].victoryPoints = 9
        env._sync_visible_vp(env.engine_players["R_1"])
        env.engine_players["R_2"].victoryPoints = 3
        env._sync_visible_vp(env.engine_players["R_2"])

        percept = env.build_percept("Maquiavelico_1", GamePhase.TURN_PLAY)

        # Misma oferta ventajosa en recursos (me dan 1 ORE, pido 1 WOOD):
        # 1) Si viene de R_1 (9 PV) -> BLOQUEO MAQUIAVÉLICO
        cfp_lider = ACLMessage(
            msg_id=10,
            performative=Performative.CFP,
            sender="R_1",
            receiver="Maquiavelico_1",
            content=TradeOffer("ORE", 1, "WOOD", 1),
            conversation_id=10,
        )
        acepta_lider, util_lider = maq.evaluate_trade_cfp(cfp_lider, percept)
        self.assertFalse(acepta_lider)
        self.assertEqual(util_lider, -100.0)
        self.assertGreaterEqual(maq.bloqueos_maquiavelicos, 1)

        # 2) Si viene de R_2 (3 PV) -> ACEPTA
        cfp_seguro = ACLMessage(
            msg_id=11,
            performative=Performative.CFP,
            sender="R_2",
            receiver="Maquiavelico_1",
            content=TradeOffer("ORE", 1, "WOOD", 1),
            conversation_id=11,
        )
        acepta_seguro, _ = maq.evaluate_trade_cfp(cfp_seguro, percept)
        self.assertTrue(acepta_seguro)

    def test_bdi_discard_recalculates_value_and_protects_reserved_cards(self) -> None:
        """Verifica que el descarte BDI recalcula valores tras cada carta y protege la reserva."""
        bdi = BDIAgent("BDI_1")
        others = [ReactiveHeuristicAgent(f"R_{i}") for i in range(1, 4)]
        env = CatanSimulationEnvironment([bdi, *others], seed=31)
        env._run_initial_setup_phase()

        # Intención: CITY (necesita 3 ORE, 2 WHEAT). Tiene 3 WHEAT, 2 ORE, 3 SHEEP -> 8 cartas (descarta 4)
        env.engine_players["BDI_1"].resources = {
            "ORE": 2, "WHEAT": 3, "SHEEP": 3, "WOOD": 0, "BRICK": 0
        }
        bdi.perceive(env.build_percept("BDI_1", GamePhase.TURN_PLAY))
        self.assertEqual(bdi.intencion_actual, "CITY")

        p_disc = env.build_percept("BDI_1", GamePhase.DISCARD, cards_to_discard=4)
        action = bdi.step(p_disc)

        self.assertEqual(sum(action.discard_resources.values()), 4)
        # Debe descartar las 3 SHEEP y solo 1 WHEAT excedente, conservando 2 ORE y 2 WHEAT
        self.assertEqual(action.discard_resources.get("SHEEP", 0), 3)
        self.assertEqual(action.discard_resources.get("WHEAT", 0), 1)
        self.assertEqual(action.discard_resources.get("ORE", 0), 0)

    def test_bdi_monopoly_event_updates_beliefs(self) -> None:
        """Verifica que el evento PLAYED_MONOPOLY pone a 0 ese recurso en los rivales."""
        bdi = BDIAgent("BDI_1")
        others = [ReactiveHeuristicAgent(f"R_{i}") for i in range(1, 4)]
        env = CatanSimulationEnvironment([bdi, *others], seed=37)
        env._run_initial_setup_phase()

        env.engine_players["R_1"].resources = {"ORE": 3, "WHEAT": 1, "SHEEP": 0, "WOOD": 0, "BRICK": 0}
        env.engine_players["R_2"].resources = {"ORE": 0, "WHEAT": 0, "SHEEP": 0, "WOOD": 0, "BRICK": 0}
        env._record_event("RESOURCES_PRODUCED", "R_1", {"resources": {"ORE": 3, "WHEAT": 1}})
        bdi.perceive(env.build_percept("BDI_1", GamePhase.TURN_PLAY))
        self.assertGreater(bdi.creencias_manos_rivales["R_1"]["ORE"], 0.0)

        # R_2 juega MONOPOLY sobre ORE y captura los 3 ORE de R_1
        env.engine_players["R_1"].resources["ORE"] = 0
        env.engine_players["R_2"].resources["ORE"] = 3
        env._record_event("PLAYED_MONOPOLY", "R_2", {"resource": "ORE", "taken": 3})
        bdi.perceive(env.build_percept("BDI_1", GamePhase.TURN_PLAY))

        self.assertEqual(bdi.creencias_manos_rivales["R_1"]["ORE"], 0.0)
        self.assertEqual(bdi.creencias_manos_rivales["R_2"]["ORE"], 3.0)


if __name__ == "__main__":
    unittest.main()

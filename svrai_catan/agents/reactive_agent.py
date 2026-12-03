"""Agente Reactivo/Heurístico correspondiente a la Fase 1 (MVP) del proyecto.

Representa al "Agente Base (No Inteligente)" de la propuesta:
1. Sin estado mental BDI: no mantiene creencias de las manos rivales ni intenciones
   persistentes a largo plazo.
2. Construcción reactiva: en cuanto junta recursos en la mano, construye inmediatamente
   (Ciudad -> Poblado -> Camino -> Carta de Desarrollo) eligiendo el vértice de mayor
   probabilidad estática de dados.
3. Comercio reactivo ingenuo 1x1: trata todos los recursos como iguales. Busca tener
   al menos 1 carta de cada tipo: si tiene 0 de un recurso y >= 2 de otro, propone o
   acepta cambiarlos 1x1 sin valorar escasez ni proteger ahorros para una Ciudad.
"""

from __future__ import annotations

from typing import Any

from ..heuristics import (
    can_afford,
    score_city_vertex,
    score_road_edge,
    score_settlement_vertex,
    select_robber_placement,
)
from ..ontology import (
    RESOURCES,
    ACLMessage,
    Action,
    ActionType,
    GamePhase,
    TradeOffer,
)
from ..percepts import Percept
from .base_agent import BaseAgent


class ReactiveHeuristicAgent(BaseAgent):
    """Agente base reactivo/heurístico del MVP (línea base 'no inteligente')."""

    def __init__(
        self,
        name: str,
        max_trade_proposals_per_turn: int = 4,
    ) -> None:
        super().__init__(name=name, agent_type="ReactiveMVP")
        self.max_trade_proposals_per_turn = max_trade_proposals_per_turn
        self._setup_covered_resources: set[str] = set()
        self._last_active_turn: int = -1
        self._attempted_trades_this_turn: set[tuple[str, str]] = set()
        self._trades_proposed_this_turn: int = 0

    def reset_for_new_game(self) -> None:
        super().reset_for_new_game()
        self._setup_covered_resources = set()
        self._last_active_turn = -1
        self._attempted_trades_this_turn = set()
        self._trades_proposed_this_turn = 0

    # ------------------------------------------------------------------
    # Bucle principal de Decisión (por subfase del entorno)
    # ------------------------------------------------------------------
    def decide(self) -> Action:
        if self.last_percept is None:
            raise RuntimeError(f"El agente {self.name} llamó a decide() sin percepción previa.")

        percept = self.last_percept
        phase = percept.phase

        if phase == GamePhase.SETUP_SETTLEMENT:
            return self._decide_setup_settlement(percept)
        if phase == GamePhase.SETUP_ROAD:
            return self._decide_setup_road(percept)
        if phase == GamePhase.DISCARD:
            return self._decide_discard(percept)
        if phase == GamePhase.MOVE_ROBBER:
            return self._decide_robber(percept)
        if phase == GamePhase.TURN_PLAY:
            return self._decide_turn_play(percept)

        return Action(ActionType.END_TURN, reason="Fase desconocida")

    # ------------------------------------------------------------------
    # Subfases de preparación inicial, descarte y ladrón
    # ------------------------------------------------------------------
    def _decide_setup_settlement(self, percept: Percept) -> Action:
        candidates = percept.legal_moves.settlements
        # El agente reactivo elige el vértice con mayor suma de probabilidad de dados
        best_vertex = max(
            candidates,
            key=lambda v: score_settlement_vertex(v, percept.board),
        )
        return Action(
            action_type=ActionType.BUILD_SETTLEMENT,
            vertex=best_vertex,
            reason="Setup reactivo: vértice con mayor probabilidad de dados",
        )

    def _decide_setup_road(self, percept: Percept) -> Action:
        own_nodes = self._get_own_network_nodes(percept)
        best_edge = max(
            percept.legal_moves.roads,
            key=lambda e: score_road_edge(e, percept.board, self.name, own_nodes),
        )
        return Action(
            action_type=ActionType.BUILD_ROAD,
            edge=best_edge,
            reason="Setup reactivo: camino inicial",
        )

    def _decide_discard(self, percept: Percept) -> Action:
        """Descarte reactivo: descarta siempre del montón más grande que tenga en la mano."""
        working = dict(percept.self_state.resources)
        discarded: dict[str, int] = {}

        for _ in range(percept.legal_moves.cards_to_discard):
            available = [r for r in RESOURCES if working[r] > 0]
            if not available:
                break
            most_abundant = max(available, key=lambda r: working[r])
            working[most_abundant] -= 1
            discarded[most_abundant] = discarded.get(most_abundant, 0) + 1

        return Action(
            action_type=ActionType.DISCARD_CARDS,
            discard_resources=discarded,
            reason="Regla del 7: descarte ingenuo del recurso más repetido",
        )

    def _decide_robber(self, percept: Percept) -> Action:
        hex_idx, victim = select_robber_placement(percept)
        return Action(
            action_type=ActionType.MOVE_ROBBER,
            hex_index=hex_idx,
            target_player=victim,
            reason="Ladrón reactivo: bloqueo de hexágono rival",
        )

    # ------------------------------------------------------------------
    # Turno principal: arquitectura reactiva por prioridad de reglas
    # ------------------------------------------------------------------
    def _decide_turn_play(self, percept: Percept) -> Action:
        if percept.turn_number != self._last_active_turn:
            self._last_active_turn = percept.turn_number
            self._attempted_trades_this_turn.clear()
            self._trades_proposed_this_turn = 0

        # Prioridad 1: Jugar carta de desarrollo disponible
        dev_action = self._try_play_dev_card(percept)
        if dev_action is not None:
            return dev_action

        # Prioridad 2: Construir inmediatamente si se dispone de recursos
        build_action = self._try_immediate_build(percept)
        if build_action is not None:
            return build_action

        # Prioridad 3: Proponer trueque reactivo 1x1 a los demás agentes
        trade_player_action = self._try_propose_reactive_trade(percept)
        if trade_player_action is not None:
            return trade_player_action

        # Prioridad 4: Comercio marítimo / banca (4:1, 3:1 o 2:1)
        trade_bank_action = self._try_bank_trade(percept)
        if trade_bank_action is not None:
            return trade_bank_action

        # Prioridad 5: Pasar turno
        return Action(ActionType.END_TURN, reason="Sin construcciones ni trueques viables")

    def _try_play_dev_card(self, percept: Percept) -> Action | None:
        playable = percept.legal_moves.playable_dev_cards
        if not playable:
            return None

        me = percept.self_state
        missing = [r for r in RESOURCES if me.resources[r] == 0]

        if "KNIGHT" in playable:
            hex_idx, victim = select_robber_placement(percept)
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="KNIGHT",
                dev_card_args={"hex_index": hex_idx, "target_player": victim},
                reason="Jugar Caballero",
            )

        if "ROADBUILDER" in playable and me.roads_left > 0 and percept.legal_moves.roads:
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="ROADBUILDER",
                reason="Jugar Construcción de Carreteras",
            )

        if "YEAROFPLENTY" in playable:
            r1 = missing[0] if len(missing) >= 1 else "ORE"
            r2 = missing[1] if len(missing) >= 2 else "WHEAT"
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="YEAROFPLENTY",
                dev_card_args={"resources": (r1, r2)},
                reason="Jugar Invento",
            )

        if "MONOPOLY" in playable:
            target_res = missing[0] if missing else "ORE"
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="MONOPOLY",
                dev_card_args={"resource": target_res},
                reason=f"Jugar Monopolio sobre {target_res}",
            )

        return None

    def _try_immediate_build(self, percept: Percept) -> Action | None:
        me = percept.self_state
        hand = me.resources
        legal = percept.legal_moves

        # 1. Ciudad
        if legal.cities and can_afford(hand, "CITY"):
            best_city = max(legal.cities, key=lambda v: score_city_vertex(v, percept.board))
            return Action(
                action_type=ActionType.BUILD_CITY,
                vertex=best_city,
                reason="Construcción reactiva: ciudad",
            )

        # 2. Poblado
        if legal.settlements and can_afford(hand, "SETTLEMENT"):
            best_settlement = max(
                legal.settlements,
                key=lambda v: score_settlement_vertex(v, percept.board),
            )
            return Action(
                action_type=ActionType.BUILD_SETTLEMENT,
                vertex=best_settlement,
                reason="Construcción reactiva: poblado",
            )

        # 3. Carta de desarrollo (reactivo: si puede pagarla la compra sin ahorrar para Ciudad)
        if legal.can_buy_dev_card:
            return Action(
                action_type=ActionType.BUY_DEV_CARD,
                reason="Compra reactiva de carta de desarrollo",
            )

        # 4. Camino (reactivo: construye camino siempre que tenga madera y arcilla y < 10 caminos)
        if legal.roads and can_afford(hand, "ROAD"):
            needs_expansion = len(legal.settlements) == 0 and me.settlements_left > 0
            if needs_expansion or len(me.roads) < 10:
                own_nodes = self._get_own_network_nodes(percept)
                best_road = max(
                    legal.roads,
                    key=lambda e: score_road_edge(e, percept.board, self.name, own_nodes),
                )
                return Action(
                    action_type=ActionType.BUILD_ROAD,
                    edge=best_road,
                    reason="Construcción reactiva: camino",
                )

        return None

    def _try_propose_reactive_trade(self, percept: Percept) -> Action | None:
        """Comercio reactivo ingenuo: si tiene 0 de algún recurso, ofrece cualquiera
        del que tenga 2 o más cartas, sin distinguir el valor de cada recurso.
        """
        if self._trades_proposed_this_turn >= self.max_trade_proposals_per_turn:
            return None

        hand = percept.self_state.resources
        missing = [r for r in RESOURCES if hand[r] == 0]
        surplus = [r for r in RESOURCES if hand[r] >= 2]

        for r_give in surplus:
            for r_want in missing:
                if r_give == r_want:
                    continue
                pair = (r_give, r_want)
                if pair not in self._attempted_trades_this_turn:
                    self._attempted_trades_this_turn.add(pair)
                    self._trades_proposed_this_turn += 1
                    return Action(
                        action_type=ActionType.PROPOSE_PLAYER_TRADE,
                        trade_offer=TradeOffer(
                            give_resource=r_give,
                            give_amount=1,
                            want_resource=r_want,
                            want_amount=1,
                        ),
                        reason=f"Oferta reactiva 1x1: doy 1 {r_give}, pido 1 {r_want}",
                    )

        return None

    def _try_bank_trade(self, percept: Percept) -> Action | None:
        hand = percept.self_state.resources
        ratios = percept.legal_moves.bank_trade_ratios

        missing = [r for r in RESOURCES if hand[r] == 0]
        if not missing:
            return None

        r_want = missing[0]
        for r_give in sorted(RESOURCES, key=lambda r: hand[r], reverse=True):
            if r_give == r_want:
                continue
            ratio = ratios.get(r_give, 4)
            if hand[r_give] > ratio:
                return Action(
                    action_type=ActionType.TRADE_BANK,
                    trade_offer=TradeOffer(
                        give_resource=r_give,
                        give_amount=ratio,
                        want_resource=r_want,
                        want_amount=1,
                    ),
                    reason=f"Comercio banca ({ratio}:1): doy {ratio} {r_give} por 1 {r_want}",
                )

        return None

    # ------------------------------------------------------------------
    # Interacción social: Respuesta reactiva ingenua a ofertas 1x1
    # ------------------------------------------------------------------
    def evaluate_trade_cfp(
        self,
        cfp_message: ACLMessage,
        percept: Percept,
    ) -> tuple[bool, float | None]:
        """Acepta un intercambio 1x1 si no tiene el recurso ofertado (o tiene solo 1)
        y tiene al menos 2 cartas del recurso pedido, SIN valorar qué recurso es más
        valioso/escaso y SIN mirar quién va ganando.
        """
        self.perceive(percept)
        offer = cfp_message.content
        if not offer.is_valid_1x1():
            return False, None

        r_offered = offer.give_resource
        r_requested = offer.want_resource
        hand = percept.self_state.resources

        needs_offered = hand.get(r_offered, 0) == 0
        can_spare_requested = hand.get(r_requested, 0) >= 2

        if needs_offered and can_spare_requested:
            return True, 1.0

        return False, 0.0

    @staticmethod
    def _get_own_network_nodes(percept: Percept) -> set[Any]:
        nodes: set[Any] = set(percept.self_state.settlements) | set(percept.self_state.cities)
        for v1, v2 in percept.self_state.roads:
            nodes.add(v1)
            nodes.add(v2)
        return nodes

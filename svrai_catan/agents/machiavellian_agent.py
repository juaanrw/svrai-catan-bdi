"""Agente BDI con Inteligencia Maquiavélica / Teoría de Juegos (Fase 3 SVRAI).

Extiende al `BDIAgent` de la Fase 2 incorporando razonamiento estratégico competitivo
(Tema 5: Teoría de Juegos en entornos de suma cero para la victoria):

1. EMBARGO COMERCIAL AL LÍDER (`umbral_bloqueo_pv = 8`):
   Aunque un trueque 1x1 tenga utilidad local positiva de recursos, en Catán solo
   gana el primero en llegar a 10 PV. Si el agente rival tiene >= 8 PV visibles
   (o >= 7 PV más cartas de desarrollo ocultas), el agente bloquea activamente
   cualquier intercambio con él (salvo que ese intercambio permita al propio agente
   maquiavélico alcanzar los 10 PV y ganar inmediatamente en su propio turno).

2. PENALIZACIÓN ESTRATÉGICA EN LA FUNCIÓN DE UTILIDAD (`calcular_penalizacion_rival`):
   En las ofertas entrantes (`evaluate_trade_cfp`), descuenta de la utilidad neta una
   penalización proporcional a la ventaja en puntos del rival y a si nuestras
   creencias (`creencias_manos_rivales`) indican que el recurso que nos pide le
   permitiría completar una Ciudad o Poblado.

3. ADJUDICACIÓN Y LADRÓN ANTI-LÍDER:
   - En la fase Award de Contract Net (`select_trade_partner`), descarta a rivales en
     zona de peligro y adjudica el contrato al contratista con menos puntos.
   - Al mover el ladrón (`_seleccionar_ladron_bdi`), prioriza bloquear y robar al
     jugador más cercano a los 10 PV.
"""

from __future__ import annotations

from ..ontology import BUILD_COSTS, DICE_PIPS, RESOURCES, ACLMessage
from ..percepts import Percept
from .bdi_agent import BDIAgent


class MachiavellianBDIAgent(BDIAgent):
    """Agente inteligente de Fase 3: BDI + Contract Net + Bloqueo Maquiavélico."""

    def __init__(
        self,
        name: str,
        max_trade_proposals_per_turn: int = 4,
        umbral_bloqueo_pv: int = 8,
    ) -> None:
        super().__init__(name=name, max_trade_proposals_per_turn=max_trade_proposals_per_turn)
        self.agent_type = "BDI_Maquiavelico"
        self.umbral_bloqueo_pv = umbral_bloqueo_pv
        self.bloqueos_maquiavelicos: int = 0

    def reset_for_new_game(self) -> None:
        super().reset_for_new_game()
        self.bloqueos_maquiavelicos = 0

    # ==================================================================
    # 1. EVALUACIÓN DE AMENAZA RIVAL (Teoría de Juegos)
    # ==================================================================
    def _puntos_amenaza_rival(self, rival_name: str, percept: Percept) -> float:
        """Estima la peligrosidad real de un rival combinando sus PV visibles
        y la probabilidad de que esconda cartas de Punto de Victoria.
        """
        info_rival = percept.public_players.get(rival_name)
        if info_rival is None:
            return 0.0
        # Cada carta de desarrollo oculta tiene ~20% de ser 1 PV secreto (5 de 25 en el mazo)
        pv_ocultos_estimados = min(2.0, 0.35 * info_rival.total_hidden_dev_cards)
        return float(info_rival.visible_victory_points) + pv_ocultos_estimados

    def _esta_en_embargo(self, rival_name: str, percept: Percept) -> bool:
        """Determina si el rival está cerca de los 10 PV (>= 8 PV) y debe ser bloqueado."""
        info_rival = percept.public_players.get(rival_name)
        if info_rival is None:
            return False

        if info_rival.visible_victory_points >= self.umbral_bloqueo_pv:
            return True

        # Si tiene 7 PV visibles y cartas de desarrollo ocultas suficientes para llegar a 8-9 PV
        if (
            info_rival.visible_victory_points >= self.umbral_bloqueo_pv - 1
            and info_rival.total_hidden_dev_cards >= 2
        ):
            return True

        return False

    def calcular_penalizacion_rival(
        self,
        rival_name: str,
        recurso_que_recibe_el_rival: str,
        percept: Percept,
    ) -> float:
        """Calcula la penalización estratégica cuando el rival se acerca a los 10 PV."""
        info_rival = percept.public_players.get(rival_name)
        if info_rival is None:
            return 0.0

        pv_rival = info_rival.visible_victory_points
        mis_pv = percept.self_state.victory_points
        penalizacion = 0.0

        # 1. Penalización al entrar en zona peligrosa (7 PV) si va por delante de nosotros
        if pv_rival >= 7 and pv_rival > mis_pv:
            penalizacion += 1.0

        # 2. Penalización por creencias: con 7+ PV, no darle el ORE/WHEAT que le completa una Ciudad
        mano_creida = self.creencias_manos_rivales.get(rival_name, {})
        if (
            pv_rival >= 7
            and recurso_que_recibe_el_rival in ("ORE", "WHEAT")
            and mano_creida.get("ORE", 0.0) >= 2.0
            and mano_creida.get("WHEAT", 0.0) >= 1.0
        ):
            penalizacion += 2.0

        return round(penalizacion, 3)

    # ==================================================================
    # 2. RESPUESTA Y ADJUDICACIÓN EN CONTRACT NET CON BLOQUEO MAQUIAVÉLICO
    # ==================================================================
    def evaluate_trade_cfp(
        self,
        cfp_message: ACLMessage,
        percept: Percept,
    ) -> tuple[bool, float | None]:
        """Evalúa un CFP entrante aplicando bloqueo maquiavélico y utilidad estratégica."""
        self.perceive(percept)
        emisor = cfp_message.sender
        oferta = cfp_message.content

        if not oferta.is_valid_1x1():
            return False, None

        # Regla Maquiavélica 1: Embargo estricto si el emisor está cerca de los 10 PV (>= 8 PV)
        if self._esta_en_embargo(emisor, percept):
            self.bloqueos_maquiavelicos += 1
            return False, -100.0

        r_recibo = oferta.give_resource
        r_entrego = oferta.want_resource
        mano = percept.self_state.resources

        if mano.get(r_entrego, 0) < 1:
            return False, 0.0

        receta = self._receta_intencion_actual(percept)
        if mano.get(r_entrego, 0) <= receta.get(r_entrego, 0):
            return False, -1.0

        # Regla Maquiavélica 2: Utilidad neta descontando la penalización estratégica del rival
        valor_recibo = self.calcular_valor_recurso(r_recibo, percept)
        valor_entrego = self.calcular_valor_recurso(r_entrego, percept)
        penalizacion = self.calcular_penalizacion_rival(emisor, r_entrego, percept)

        utilidad_estrategica = round(valor_recibo - valor_entrego - penalizacion, 3)

        if utilidad_estrategica >= 1.5:
            return True, utilidad_estrategica

        if valor_recibo - valor_entrego >= 1.5 and utilidad_estrategica < 1.5:
            self.bloqueos_maquiavelicos += 1

        return False, utilidad_estrategica

    def select_trade_partner(
        self,
        proposals: list[ACLMessage],
        percept: Percept,
    ) -> ACLMessage | None:
        """Fase Award de Contract Net: adjudica siempre al contratista fuera de embargo
        con menos puntos de victoria; si solo responde un rival en embargo, solo acepta
        si ese intercambio nos permite construir de inmediato en nuestro propio turno.
        """
        if not proposals:
            return None

        seguros = [
            msg for msg in proposals if not self._esta_en_embargo(msg.sender, percept)
        ]

        if seguros:
            return min(
                seguros,
                key=lambda msg: (
                    percept.public_players[msg.sender].visible_victory_points,
                    self._puntos_amenaza_rival(msg.sender, percept),
                ),
            )

        # Si el único que acepta está en >= 8 PV, solo comerciar en NUESTRO turno si la carta
        # recibida nos completa inmediatamente nuestra construcción actual (ciudad/poblado)
        if self._trueque_completa_intencion(proposals[0].content.want_resource, percept):
            return proposals[0]

        self.bloqueos_maquiavelicos += 1
        return None

    def _trueque_completa_intencion(self, recurso_recibido: str, percept: Percept) -> bool:
        """Comprueba si recibir 1 unidad de `recurso_recibido` completa ya la construcción."""
        mano_simulada = dict(percept.self_state.resources)
        mano_simulada[recurso_recibido] = mano_simulada.get(recurso_recibido, 0) + 1
        receta = BUILD_COSTS[self.intencion_actual]
        return all(mano_simulada.get(r, 0) >= req for r, req in receta.items())

    # ==================================================================
    # 3. LADRÓN MAQUIAVÉLICO (Focalizado contra el líder de la partida)
    # ==================================================================
    def _seleccionar_ladron_bdi(self, percept: Percept) -> tuple[int, str | None]:
        """Extiende la selección del ladrón priorizando castigar al rival más cercano a 10 PV."""
        me = percept.agent_name
        board = percept.board
        valores = {r: self.calcular_valor_recurso(r, percept) for r in RESOURCES}

        mejor_hex = percept.legal_moves.robber_hexes[0]
        mejor_score = -1e9
        mejor_victima: str | None = None

        for hex_idx in percept.legal_moves.robber_hexes:
            hex_info = board.hexes[hex_idx]
            pips = DICE_PIPS.get(hex_info.dice_num, 0)

            propios = 0
            impacto_rivales = 0.0
            for v_coord in hex_info.vertices:
                v_info = board.vertices[v_coord]
                if v_info.owner == me:
                    propios += 2 if v_info.building == "CITY" else 1
                elif v_info.owner is not None:
                    peso_edificio = 2.0 if v_info.building == "CITY" else 1.0
                    amenaza_propietario = self._puntos_amenaza_rival(v_info.owner, percept)
                    # Priorizar bloquear hexágonos productivos del jugador líder (>= 7 PV)
                    multiplicador_lider = 1.6 if amenaza_propietario >= 7.0 else 1.0
                    impacto_rivales += peso_edificio * multiplicador_lider

            if propios > 0:
                score_hex = -100.0 * propios + pips
            elif hex_info.resource_type == "DESERT":
                score_hex = -5.0
            else:
                score_hex = pips * (1.0 + 1.5 * impacto_rivales)

            candidatos = percept.legal_moves.robber_targets_by_hex.get(hex_idx, ())
            victima: str | None = None
            if candidatos:
                # En ese hexágono, robar preferentemente al líder o a quien tenga mejores cartas
                victima = max(
                    candidatos,
                    key=lambda r_name: (
                        1 if self._esta_en_embargo(r_name, percept) else 0,
                        self._puntos_amenaza_rival(r_name, percept),
                        self._valor_esperado_mano_rival(r_name, valores),
                    ),
                )
                score_hex += (
                    1.5 * self._puntos_amenaza_rival(victima, percept)
                    + 2.0 * self._valor_esperado_mano_rival(victima, valores)
                )

            if score_hex > mejor_score:
                mejor_score = score_hex
                mejor_hex = hex_idx
                mejor_victima = victima

        return mejor_hex, mejor_victima

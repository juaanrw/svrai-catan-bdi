"""Agente Deliberativo BDI con Contract Net y Valoración de Recursos (Fase 2 SVRAI).

Implementa de forma clara, legible y trazable los conceptos de los Temas 2 y 4:
1. CREENCIAS (`creencias_manos_rivales`):
   Rastrea qué recursos tiene cada rival en la mano a partir de los eventos públicos
   del tablero (tiradas de dados, construcciones, trueques y descartes).
2. DESEOS E INTENCIONES (`intencion_actual`):
   Mantiene una intención de construcción persistente ("CITY", "SETTLEMENT", "ROAD"
   o "DEV_CARD") que no cambia caprichosamente en cada turno salvo que se cumpla o
   deje de ser viable.
3. FUNCIÓN DE VALOR DE RECURSOS (`calcular_valor_recurso`) Y CONTRACT NET PROTOCOL:
   Asigna un valor numérico a cada recurso combinando:
     - Cuánto lo necesita el agente para su intención actual.
     - Cuánto escasea ese recurso en las manos de los jugadores según sus creencias.
   Con este valor, comercia sus recursos excedentes de MENOR valor por los recursos
   necesarios de MAYOR valor mediante el protocolo Contract Net (CFP -> PROPOSE/REFUSE -> AWARD).
"""

from __future__ import annotations

from ..heuristics import (
    can_afford,
    score_city_vertex,
    score_road_edge,
    score_settlement_vertex,
)
from ..ontology import (
    BUILD_COSTS,
     DICE_PIPS,
    RESOURCES,
    ACLMessage,
    Action,
    ActionType,
    GamePhase,
    TradeOffer,
)
from ..percepts import Percept, PublicEvent
from . reactive_agent import ReactiveHeuristicAgent


class BDIAgent(ReactiveHeuristicAgent):
    """Agente inteligente de Fase 2: arquitectura híbrida (reactiva espacial + BDI comercial)."""

    def __init__(
        self,
        name: str,
        max_trade_proposals_per_turn: int = 4,
    ) -> None:
        super().__init__(name=name, max_trade_proposals_per_turn=max_trade_proposals_per_turn)
        self.agent_type = "BDI_Fase2"

        # 1. CREENCIAS: estimación de cuántos recursos de cada tipo tiene cada rival
        self.creencias_manos_rivales: dict[str, dict[str, float]] = {}

        # 2. INTENCIÓN PERSISTENTE: hito de construcción actual ("SETTLEMENT", "CITY", "ROAD", "DEV_CARD")
        self.intencion_actual: str = "SETTLEMENT"

    def reset_for_new_game(self) -> None:
        super().reset_for_new_game()
        self.creencias_manos_rivales = {}
        self.intencion_actual = "SETTLEMENT"

    # ==================================================================
    # 1. PERCEPCIÓN Y ACTUALIZACIÓN DE CREENCIAS (Belief Revision)
    # ==================================================================
    def perceive(self, percept: Percept) -> None:
        """Actualiza la percepción actual, las creencias sobre rivales y la intención BDI."""
        super().perceive(percept)

        # Inicializar diccionario de creencias la primera vez que vemos a los rivales
        for rival_name in percept.public_players:
            if rival_name not in self.creencias_manos_rivales:
                self.creencias_manos_rivales[rival_name] = {r: 0.0 for r in RESOURCES}

        # Procesar todos los eventos públicos ocurridos desde nuestra última percepción
        for evento in percept.recent_events:
            self._actualizar_creencias_con_evento(evento)

        # Ajustar las creencias para que sumen exactamente el total público de cartas de cada rival
        self._sincronizar_creencias_con_totales_publicos(percept)

        # Actualizar (o mantener) la intención de construcción solo en TURN_PLAY,
        # donde LegalMoves contiene las construcciones legales del tablero.
        if percept.phase == GamePhase.TURN_PLAY:
            self._deliberar_intencion(percept)

    def _decide_setup_settlement(self, percept: Percept) -> Action:
        """En el setup inicial, el agente BDI busca tanto probabilidad de dados como
        cubrir recursos diversos para no depender de un único recurso.
        """
        candidates = percept.legal_moves.settlements
        best_vertex = max(
            candidates,
            key=lambda v: score_settlement_vertex(
                v, percept.board, covered_resources=self._setup_covered_resources
            ),
        )
        for hex_idx in percept.board.vertices[best_vertex].adjacent_hexes:
            res_type = percept.board.hexes[hex_idx].resource_type
            if res_type != "DESERT":
                self._setup_covered_resources.add(res_type)

        return Action(
            action_type=ActionType.BUILD_SETTLEMENT,
            vertex=best_vertex,
            reason="Setup BDI: vértice con máxima probabilidad y diversidad de recursos",
        )

    def _actualizar_creencias_con_evento(self, evento: PublicEvent) -> None:
        """Deduce ganancias y gastos de recursos de los rivales según las reglas públicas."""
        actor = evento.actor
        tipo = evento.event_type
        datos = evento.details

        # A) Eventos donde un rival gana recursos conocidos públicamente
        if tipo in ("INITIAL_RESOURCES", "RESOURCES_PRODUCED"):
            if actor in self.creencias_manos_rivales:
                for r, cant in datos.get("resources", {}).items():
                    self.creencias_manos_rivales[actor][r] += float(cant)

        elif tipo == "PLAYED_YEAROFPLENTY":
            if actor in self.creencias_manos_rivales:
                for r in datos.get("resources", ()):
                    self.creencias_manos_rivales[actor][r] += 1.0

        # B) Eventos donde un rival gasta recursos conocidos para construir o comprar
        elif tipo == "BUILT_ROAD" and actor in self.creencias_manos_rivales:
            self._restar_coste_creencia(actor, BUILD_COSTS["ROAD"])
        elif tipo == "BUILT_SETTLEMENT" and actor in self.creencias_manos_rivales:
            self._restar_coste_creencia(actor, BUILD_COSTS["SETTLEMENT"])
        elif tipo == "BUILT_CITY" and actor in self.creencias_manos_rivales:
            self._restar_coste_creencia(actor, BUILD_COSTS["CITY"])
        elif tipo == "BOUGHT_DEV_CARD" and actor in self.creencias_manos_rivales:
            self._restar_coste_creencia(actor, BUILD_COSTS["DEV_CARD"])

        # C) Eventos de comercio y descartes
        elif tipo == "BANK_TRADE" and actor in self.creencias_manos_rivales:
            r_da = datos["give_resource"]
            cant_da = float(datos["give_amount"])
            r_recibe = datos["want_resource"]
            self.creencias_manos_rivales[actor][r_da] = max(
                0.0, self.creencias_manos_rivales[actor][r_da] - cant_da
            )
            self.creencias_manos_rivales[actor][r_recibe] += 1.0

        elif tipo == "PLAYER_TRADE":
            socio = datos["partner"]
            r_da = datos["give_resource"]
            cant_da = float(datos["give_amount"])
            r_pide = datos["want_resource"]
            cant_pide = float(datos["want_amount"])

            if actor in self.creencias_manos_rivales:
                self.creencias_manos_rivales[actor][r_da] = max(
                    0.0, self.creencias_manos_rivales[actor][r_da] - cant_da
                )
                self.creencias_manos_rivales[actor][r_pide] += cant_pide
            if socio in self.creencias_manos_rivales:
                self.creencias_manos_rivales[socio][r_pide] = max(
                    0.0, self.creencias_manos_rivales[socio][r_pide] - cant_pide
                )
                self.creencias_manos_rivales[socio][r_da] += cant_da

        elif tipo == "CARDS_DISCARDED" and actor in self.creencias_manos_rivales:
            for r, cant in datos.get("resources", {}).items():
                self.creencias_manos_rivales[actor][r] = max(
                    0.0, self.creencias_manos_rivales[actor][r] - float(cant)
                )

        elif tipo == "PLAYED_MONOPOLY":
            res_monopolizado = datos.get("resource")
            capturado = float(datos.get("taken", 0))
            if res_monopolizado in RESOURCES:
                for rival in self.creencias_manos_rivales:
                    if rival != actor:
                        self.creencias_manos_rivales[rival][res_monopolizado] = 0.0
                if actor in self.creencias_manos_rivales:
                    self.creencias_manos_rivales[actor][res_monopolizado] += capturado

        # D) Robo con el ladrón (carta oculta: restamos proporcionalmente a la víctima)
        elif tipo == "ROBBER_MOVED" and datos.get("stole_card"):
            victima = datos.get("victim")
            if victima in self.creencias_manos_rivales:
                mano_v = self.creencias_manos_rivales[victima]
                r_mas_probable = max(RESOURCES, key=lambda r: mano_v[r])
                if mano_v[r_mas_probable] > 0:
                    mano_v[r_mas_probable] = max(0.0, mano_v[r_mas_probable] - 1.0)
                    if actor in self.creencias_manos_rivales:
                        self.creencias_manos_rivales[actor][r_mas_probable] += 1.0

    def _restar_coste_creencia(self, rival: str, coste: dict[str, int]) -> None:
        mano_creida = self.creencias_manos_rivales[rival]
        for r, cant in coste.items():
            mano_creida[r] = max(0.0, mano_creida[r] - float(cant))

    def _sincronizar_creencias_con_totales_publicos(self, percept: Percept) -> None:
        """Asegura que la suma creída de cada rival coincida con su nº público de cartas."""
        for rival, info_publica in percept.public_players.items():
            total_real = float(info_publica.total_resource_cards)
            mano_creida = self.creencias_manos_rivales[rival]
            suma_creida = sum(mano_creida.values())

            if total_real == 0:
                for r in RESOURCES:
                    mano_creida[r] = 0.0
            elif suma_creida > 0:
                factor = total_real / suma_creida
                for r in RESOURCES:
                    mano_creida[r] = round(mano_creida[r] * factor, 2)
            else:
                # Si no sabemos qué tiene, repartimos de forma uniforme
                for r in RESOURCES:
                    mano_creida[r] = round(total_real / len(RESOURCES), 2)

    # ==================================================================
    # 2. DELIBERACIÓN DE INTENCIONES (Desires -> Persistent Intentions)
    # ==================================================================
    def _deliberar_intencion(self, percept: Percept) -> None:
        """Selecciona y mantiene la intención de construcción actual (Tema 2: Persistencia)."""
        me = percept.self_state
        mano = me.resources
        legal = percept.legal_moves

        # Comprobar si la intención actual sigue siendo legal en el tablero
        intencion_sigue_viable = (
            (self.intencion_actual == "CITY" and bool(legal.cities) and me.cities_left > 0)
            or (self.intencion_actual == "SETTLEMENT" and bool(legal.settlements) and me.settlements_left > 0)
            or (self.intencion_actual == "ROAD" and bool(legal.roads) and me.roads_left > 0 and len(legal.settlements) == 0)
            or (self.intencion_actual == "DEV_CARD" and percept.board.dev_cards_remaining > 0)
        )

        # Si tenemos a tiro una Ciudad (tenemos poblado mejorable y ya acumulamos mineral/trigo), priorizar Ciudad
        if legal.cities and me.cities_left > 0 and (
            mano["ORE"] >= 2 or (mano["ORE"] >= 1 and mano["WHEAT"] >= 2) or me.settlements_left == 0
        ):
            self.intencion_actual = "CITY"
            return

        # Si tenemos hueco para Poblado, priorizar Poblado antes que seguir gastando en caminos
        if legal.settlements and me.settlements_left > 0:
            self.intencion_actual = "SETTLEMENT"
            return

        # Si la intención previa sigue siendo viable, la mantenemos (persistencia BDI)
        if intencion_sigue_viable:
            return

        # Reconsideración de intención cuando la anterior dejó de ser viable
        if not legal.settlements and me.settlements_left > 0 and me.roads_left > 0 and legal.roads:
            self.intencion_actual = "ROAD"
        elif legal.cities and me.cities_left > 0:
            self.intencion_actual = "CITY"
        else:
            self.intencion_actual = "DEV_CARD"

    def _receta_intencion_actual(self, percept: Percept) -> dict[str, int]:
        """Devuelve los recursos que necesita proteger/conseguir según su intención BDI.

        Nota clave: si la intención inmediata es abrir un camino ("ROAD") para poder
        construir después un poblado, protege también 1 WHEAT y 1 SHEEP para no regalarlos
        mientras construye la carretera.
        """
        if self.intencion_actual == "ROAD" and percept.self_state.settlements_left > 0:
            return BUILD_COSTS["SETTLEMENT"]
        return BUILD_COSTS[self.intencion_actual]

    def _try_play_dev_card(self, percept: Percept) -> Action | None:
        """Juega cartas de desarrollo aprovechando creencias BDI y valor de recursos."""
        playable = percept.legal_moves.playable_dev_cards
        if not playable:
            return None

        me = percept.self_state

        if "KNIGHT" in playable:
            # Usa _seleccionar_ladron_bdi (y en Fase 3, su versión maquiavélica anti-líder)
            hex_idx, victim = self._seleccionar_ladron_bdi(percept)
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="KNIGHT",
                dev_card_args={"hex_index": hex_idx, "target_player": victim},
                reason="Caballero BDI: desplaza ladrón usando creencias y valoración",
            )

        if "ROADBUILDER" in playable and me.roads_left > 0 and percept.legal_moves.roads:
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="ROADBUILDER",
                reason="Construcción de Carreteras BDI",
            )

        if "YEAROFPLENTY" in playable:
            mano_sim = dict(me.resources)
            picks: list[str] = []
            for _ in range(2):
                mejor_r = max(
                    RESOURCES,
                    key=lambda r: self.calcular_valor_recurso(r, percept, mano_override=mano_sim),
                )
                picks.append(mejor_r)
                mano_sim[mejor_r] += 1
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="YEAROFPLENTY",
                dev_card_args={"resources": tuple(picks)},
                reason=f"Invento BDI: toma los 2 recursos de mayor valor ({picks})",
            )

        if "MONOPOLY" in playable:
            valores = {r: self.calcular_valor_recurso(r, percept) for r in RESOURCES}
            target_res = max(
                RESOURCES,
                key=lambda r: (
                    self._cantidad_creida_en_rivales(r) * valores[r],
                    valores[r],
                ),
            )
            return Action(
                action_type=ActionType.PLAY_DEV_CARD,
                dev_card="MONOPOLY",
                dev_card_args={"resource": target_res},
                reason=f"Monopolio BDI sobre {target_res} según creencias de manos rivales",
            )

        return None

    def _try_immediate_build(self, percept: Percept) -> Action | None:
        """Construcción guiada por la intención BDI (sin malgastar recursos reservados)."""
        me = percept.self_state
        mano = me.resources
        legal = percept.legal_moves

        # 1. Ciudad (+1 PV y duplica producción)
        if legal.cities and can_afford(mano, "CITY"):
            mejor_ciudad = max(legal.cities, key=lambda v: score_city_vertex(v, percept.board))
            return Action(
                action_type=ActionType.BUILD_CITY,
                vertex=mejor_ciudad,
                reason=f"Construcción BDI (Intención={self.intencion_actual}): mejorar a ciudad",
            )

        # 2. Poblado (+1 PV)
        if legal.settlements and can_afford(mano, "SETTLEMENT"):
            mejor_poblado = max(
                legal.settlements,
                key=lambda v: score_settlement_vertex(v, percept.board),
            )
            return Action(
                action_type=ActionType.BUILD_SETTLEMENT,
                vertex=mejor_poblado,
                reason=f"Construcción BDI (Intención={self.intencion_actual}): construir poblado",
            )

        # 3. Camino: si nuestra intención es ROAD, necesitamos abrir hueco, nos sobra material o disputamos Gran Ruta
        if legal.roads and can_afford(mano, "ROAD"):
            necesita_abrir_hueco = self.intencion_actual == "ROAD" or (
                len(legal.settlements) == 0 and me.settlements_left > 0
            )
            sobra_material_camino = (
                (mano["BRICK"] >= 2 and mano["WOOD"] >= 2)
                or (me.total_resources >= 7 and (mano["BRICK"] >= 2 or mano["WOOD"] >= 2))
            )
            disputa_gran_ruta = (
                not me.longest_road_flag and me.max_road_length >= 4 and len(me.roads) < 10
            )
            if necesita_abrir_hueco or sobra_material_camino or disputa_gran_ruta:
                own_nodes = self._get_own_network_nodes(percept)
                mejor_camino = max(
                    legal.roads,
                    key=lambda e: score_road_edge(e, percept.board, self.name, own_nodes),
                )
                return Action(
                    action_type=ActionType.BUILD_ROAD,
                    edge=mejor_camino,
                    reason=f"Construcción BDI (Intención={self.intencion_actual}): extender carretera",
                )

        # 4. Carta de desarrollo: solo si no estamos a 1 carta de completar una Ciudad
        if legal.can_buy_dev_card:
            casi_ciudad = bool(legal.cities) and mano["ORE"] >= 2 and mano["WHEAT"] >= 2
            if not casi_ciudad:
                return Action(
                    action_type=ActionType.BUY_DEV_CARD,
                    reason=f"Compra BDI (Intención={self.intencion_actual}): carta de desarrollo",
                )

        return None

    # ==================================================================
    # 3. FUNCIÓN DE VALOR DE CADA RECURSO (Necesidad + Escasez en Mesa)
    # ==================================================================
    def calcular_valor_recurso(
        self,
        recurso: str,
        percept: Percept,
        mano_override: dict[str, int] | None = None,
    ) -> float:
        """Calcula cuánto vale 1 carta de `recurso` para el agente en este instante.

        Fórmula sencilla y transparente:
            Valor(r) = Valor_Necesidad(r) + Valor_Escasez(r)

        1) Valor_Necesidad(r):
           - 6.5 puntos si me falta `r` para completar mi `intencion_actual` (+1.5 extra
             si solo me falta 1 unidad de ese recurso).
           - 5.0 puntos si ya tengo la cantidad justa que pide mi `intencion_actual`
             (para proteger esa reserva y no regalarla en un trueque).
           - Si me sobra para la intención actual, conserva un valor moderado (2.5) si es
             un recurso clave de ciudad (ORE/WHEAT) y tenemos pocas copias, o baja hasta
             0.5 cuantas más copias repetidas tengamos en la mano.

        2) Valor_Escasez(r):
           - Calcula cuántas cartas de `r` hay en total en las manos de los 4 jugadores
             (mi mano + `creencias_manos_rivales`).
           - Cuanto más escaso es en la mesa, mayor es su valor: `2.5 / (1.0 + total_en_manos)`.
        """
        me = percept.self_state
        mano = mano_override if mano_override is not None else me.resources
        receta = self._receta_intencion_actual(percept)
        necesito = receta.get(recurso, 0)
        tengo = mano.get(recurso, 0)

        # 1. Valor por necesidad propia según nuestra intención BDI
        if tengo < necesito:
            valor_necesidad = 6.5
            if necesito - tengo == 1:
                valor_necesidad += 1.5
        elif necesito > 0 and tengo == necesito:
            # Carta reservada para nuestra intención actual: protegida frente a trueques
            valor_necesidad = 5.0
        else:
            # Carta excedente respecto a la intención actual
            excedente = tengo - necesito
            # No malvender nuestras primeras copias de ORE/WHEAT si aún podemos hacer ciudades
            if recurso in ("ORE", "WHEAT") and me.cities_left > 0 and tengo <= 2:
                valor_necesidad = 2.8 - 0.3 * excedente
            else:
                valor_necesidad = max(0.4, 1.8 - 0.4 * excedente)

        # 2. Valor por escasez global según nuestras creencias de las manos de todos los jugadores
        total_en_manos = float(tengo)
        for mano_rival in self.creencias_manos_rivales.values():
            total_en_manos += mano_rival.get(recurso, 0.0)

        valor_escasez = 2.5 / (1.0 + total_en_manos)

        return round(valor_necesidad + valor_escasez, 3)

    def _cantidad_creida_en_rivales(self, recurso: str) -> float:
        """Suma cuántas unidades de `recurso` creemos que tienen los 3 rivales en total."""
        return sum(
            mano_rival.get(recurso, 0.0)
            for mano_rival in self.creencias_manos_rivales.values()
        )

    # ==================================================================
    # 4. NEGOCIACIÓN CONTRACT NET BASADA EN VALOR / UTILIDAD
    # ==================================================================
    def _try_propose_reactive_trade(self, percept: Percept) -> Action | None:
        """Inicia un CFP (Call for Proposal) cambiando el excedente de MENOR valor
        por el recurso necesario de MAYOR valor que creemos disponible en los rivales.
        """
        if self._trades_proposed_this_turn >= self.max_trade_proposals_per_turn:
            return None

        mano = percept.self_state.resources
        receta = self._receta_intencion_actual(percept)
        valores = {r: self.calcular_valor_recurso(r, percept) for r in RESOURCES}

        # Recursos que nos sobran (por encima de lo reservado para nuestra intención),
        # ordenados de MENOR valor a mayor valor
        recursos_para_dar = sorted(
            [r for r in RESOURCES if mano[r] > receta.get(r, 0)],
            key=lambda r: valores[r],
        )

        # Recursos que nos faltan para nuestra intención, ordenados de MAYOR valor a menor valor,
        # priorizando aquellos que según nuestras creencias algún rival tiene en su mano
        recursos_que_faltan = sorted(
            [r for r in RESOURCES if mano[r] < receta.get(r, 0)],
            key=lambda r: (
                1 if self._cantidad_creida_en_rivales(r) >= 0.4 else 0,
                valores[r],
            ),
            reverse=True,
        )

        for r_dar in recursos_para_dar:
            for r_pedir in recursos_que_faltan:
                if r_dar == r_pedir:
                    continue
                # Solo proponer si lo que pedimos tiene estrictamente más valor que lo que damos
                if valores[r_pedir] <= valores[r_dar]:
                    continue

                par = (r_dar, r_pedir)
                if par not in self._attempted_trades_this_turn:
                    self._attempted_trades_this_turn.add(par)
                    self._trades_proposed_this_turn += 1
                    return Action(
                        action_type=ActionType.PROPOSE_PLAYER_TRADE,
                        trade_offer=TradeOffer(
                            give_resource=r_dar,
                            give_amount=1,
                            want_resource=r_pedir,
                            want_amount=1,
                        ),
                        reason=(
                            f"CFP BDI (Intención={self.intencion_actual}): doy 1 {r_dar} "
                            f"(val={valores[r_dar]:.2f}) por 1 {r_pedir} (val={valores[r_pedir]:.2f})"
                        ),
                    )

        return None

    def evaluate_trade_cfp(
        self,
        cfp_message: ACLMessage,
        percept: Percept,
    ) -> tuple[bool, float | None]:
        """Actúa como Contratista en el Contract Net Protocol evaluando la utilidad del trueque.

        Utilidad = Valor(recurso_que_recibo) - Valor(recurso_que_entrego).
        Solo emite `[propose]` si:
          1. Le sobra el recurso solicitado (sin romper la reserva de su intención actual).
          2. El recurso que recibe tiene un valor significativamente mayor que el que entrega.
        """
        self.perceive(percept)
        oferta = cfp_message.content
        if not oferta.is_valid_1x1():
            return False, None

        r_recibo = oferta.give_resource
        r_entrego = oferta.want_resource
        mano = percept.self_state.resources

        if mano.get(r_entrego, 0) < 1:
            return False, 0.0

        # No entregar nunca una carta que necesitamos conservar para nuestra intención actual
        receta = self._receta_intencion_actual(percept)
        if mano.get(r_entrego, 0) <= receta.get(r_entrego, 0):
            return False, -1.0

        valor_recibo = self.calcular_valor_recurso(r_recibo, percept)
        valor_entrego = self.calcular_valor_recurso(r_entrego, percept)
        utilidad_neta = round(valor_recibo - valor_entrego, 3)

        # Aceptar únicamente si ganamos valor neto claro en el intercambio
        if utilidad_neta >= 1.5:
            return True, utilidad_neta

        return False, utilidad_neta

    def select_trade_partner(
        self,
        proposals: list[ACLMessage],
        percept: Percept,
    ) -> ACLMessage | None:
        """Fase de Adjudicación (Award) del Contract Net Protocol.

        Si varios contratistas aceptan la oferta, elige aquel que tenga menos puntos
        visibles (o menor utilidad rival) para no beneficiar innecesariamente a rivales fuertes.
        """
        if not proposals:
            return None
        return min(
            proposals,
            key=lambda msg: (
                percept.public_players[msg.sender].visible_victory_points,
                msg.utility if msg.utility is not None else 0.0,
            ),
        )

    # ==================================================================
    # 5. USO DEL VALOR DE RECURSOS EN BANCA, DESCARTE Y LADRÓN
    # ==================================================================
    def _try_bank_trade(self, percept: Percept) -> Action | None:
        """Cambia con la banca/puerto el excedente de MENOR valor por el faltante de MAYOR valor."""
        me = percept.self_state
        mano = me.resources
        ratios = percept.legal_moves.bank_trade_ratios
        receta = self._receta_intencion_actual(percept)
        valores = {r: self.calcular_valor_recurso(r, percept) for r in RESOURCES}

        faltantes = sorted(
            [r for r in RESOURCES if mano[r] < receta.get(r, 0)],
            key=lambda r: valores[r],
            reverse=True,
        )
        if not faltantes and me.total_resources >= 8:
            # Si tenemos 8+ cartas, cambiar excedente por el recurso de mayor valor
            faltantes = [max(RESOURCES, key=lambda r: valores[r])]

        if not faltantes:
            return None

        r_pedir = faltantes[0]
        candidatos_dar = sorted(RESOURCES, key=lambda r: valores[r])
        for r_dar in candidatos_dar:
            if r_dar == r_pedir:
                continue
            ratio = ratios.get(r_dar, 4)
            reserva = receta.get(r_dar, 0)
            if mano[r_dar] - reserva >= ratio or (me.total_resources >= 6 and mano[r_dar] >= ratio):
                return Action(
                    action_type=ActionType.TRADE_BANK,
                    trade_offer=TradeOffer(
                        give_resource=r_dar,
                        give_amount=ratio,
                        want_resource=r_pedir,
                        want_amount=1,
                    ),
                    reason=f"Banca BDI ({ratio}:1): entrego {r_dar} (bajo valor) por {r_pedir} (alto valor)",
                )

        return None

    def _decide_discard(self, percept: Percept) -> Action:
        """Con un 7, descarta siempre las cartas de MENOR valor según `calcular_valor_recurso`."""
        mano_temp = dict(percept.self_state.resources)
        descartadas: dict[str, int] = {}

        for _ in range(percept.legal_moves.cards_to_discard):
            disponibles = [r for r in RESOURCES if mano_temp[r] > 0]
            if not disponibles:
                break
            # Elegir el recurso disponible con menor valor actual recalculado sobre mano_temp
            peor_recurso = min(
                disponibles,
                key=lambda r: (
                    self.calcular_valor_recurso(r, percept, mano_override=mano_temp),
                    -mano_temp[r],
                ),
            )
            mano_temp[peor_recurso] -= 1
            descartadas[peor_recurso] = descartadas.get(peor_recurso, 0) + 1

        return Action(
            action_type=ActionType.DISCARD_CARDS,
            discard_resources=descartadas,
            reason="Descarte BDI: elimina primero los recursos de menor valor",
        )

    def _decide_robber(self, percept: Percept) -> Action:
        """Coloca el ladrón y elige víctima priorizando robar a quien creemos que tiene
        recursos de ALTO valor para nosotros.
        """
        hex_idx, victim = self._seleccionar_ladron_bdi(percept)
        return Action(
            action_type=ActionType.MOVE_ROBBER,
            hex_index=hex_idx,
            target_player=victim,
            reason="Ladrón BDI: bloquea hexágono rival y roba mano con recursos valiosos",
        )

    def _seleccionar_ladron_bdi(self, percept: Percept) -> tuple[int, str | None]:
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
            rivales = 0
            for v_coord in hex_info.vertices:
                v_info = board.vertices[v_coord]
                if v_info.owner == me:
                    propios += 2 if v_info.building == "CITY" else 1
                elif v_info.owner is not None:
                    rivales += 2 if v_info.building == "CITY" else 1

            if propios > 0:
                score_hex = -100.0 * propios + pips
            elif hex_info.resource_type == "DESERT":
                score_hex = -5.0
            else:
                score_hex = pips * (1.0 + 1.5 * rivales)

            candidatos = percept.legal_moves.robber_targets_by_hex.get(hex_idx, ())
            victima: str | None = None
            if candidatos:
                # Valor esperado de la carta que robaríamos a cada rival según nuestras creencias
                victima = max(
                    candidatos,
                    key=lambda r_name: self._valor_esperado_mano_rival(r_name, valores),
                )
                score_hex += 2.0 * self._valor_esperado_mano_rival(victima, valores)

            if score_hex > mejor_score:
                mejor_score = score_hex
                mejor_hex = hex_idx
                mejor_victima = victima

        return mejor_hex, mejor_victima

    def _valor_esperado_mano_rival(self, rival_name: str, valores: dict[str, float]) -> float:
        mano_creida = self.creencias_manos_rivales.get(rival_name, {})
        total = sum(mano_creida.values())
        if total <= 0:
            return 0.0
        return sum(cant * valores[r] for r, cant in mano_creida.items()) / total

    def _current_target_recipe(self, percept: Percept) -> dict[str, int]:
        """Usa la intención persistente BDI como receta objetivo."""
        return BUILD_COSTS[self.intencion_actual]

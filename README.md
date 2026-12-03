# Coordinación y Negociación Multi-Agente sobre Catán (SVRAI)

Proyecto final de la asignatura **Síntesis, Verificación y Razonamiento de Agentes Inteligentes (SVRAI)**.

Este repositorio contiene las **Fases 1 (MVP), 2 (BDI + Contract Net) y 3 (Teoría de Juegos / Inteligencia Maquiavélica y Experimentación)** funcionales: un ecosistema de **4 agentes autónomos** integrados sobre el motor open-source [`catan-rl`](./catan-rl) actuando como *caja negra* de validación de reglas y tablero hexagonal, ejecutándose de forma rápida por consola (*headless*, sin dependencia de `pygame`).

---

## Estructura del Proyecto

```text
proyecto/
├── catan-rl/                        # Motor base open-source (intacto, usado como caja negra)
├── svrai_catan/                     # Paquete Python del sistema multi-agente SVRAI
│   ├── ontology.py                  # Ontología compartida: recursos, costes, acciones y actos FIPA-ACL
│   ├── percepts.py                  # Percepciones inmutables con observabilidad parcial (sin ver manos rivales)
│   ├── heuristics.py                # Heurísticas espaciales estáticas (pips de dados, caminos, ladrón, descarte)
│   ├── protocol.py                  # Canal de negociación mediante paso de mensajes (CFP / PROPOSE / REFUSE / AWARD)
│   ├── environment.py               # Adaptador headless de catan-rl y bucle del simulador de 4 jugadores
│   ├── metrics.py                   # Recolección de las 4 métricas experimentales y comparativa por arquitectura
│   └── agents/
│       ├── base_agent.py            # Interfaz abstracta BaseAgent: ciclo percibir -> decidir -> actuar
│       ├── reactive_agent.py        # Fase 1 (MVP): heurísticas estáticas + comercio reactivo ingenuo 1x1
│       ├── bdi_agent.py             # Fase 2 (BDI): creencias de manos rivales + valor de recursos + CNP
│       └── machiavellian_agent.py   # Fase 3 (Teoría de Juegos): bloqueo maquiavélico a líderes + ladrón estratégico
├── tests/
│   └── test_mvp.py                  # Suite de 11 tests unitarios y de integración (Fases 1, 2 y 3)
├── run_mvp.py                       # Script CLI para ejecutar partidas trazadas o torneos individuales
└── run_experiments.py               # Script de experimentación completa (ejecuta los 5 escenarios del informe)
```

---

## Alineación con la Asignatura (Fases 1, 2 y 3)

1. **Entorno con Información Imperfecta (Tema 1):** `CatanSimulationEnvironment` nunca expone las instancias internas de los rivales. Cada agente recibe un objeto `Percept` de solo lectura con su propia mano privada, el estado público del grafo y solo el **tamaño total** de la mano de cada rival.
2. **Fase 1 — Agente Base Reactivo (`ReactiveHeuristicAgent`):** Construye con heurísticas estáticas locales y comercia `1x1` de forma ingenua (cuando tiene `0` de un recurso, ofrece cualquiera del que tenga `>= 2`, sin valorar escasez, sin mantener intenciones persistentes y sin evaluar quién va ganando).
3. **Fase 2 — Agente Deliberativo BDI + Contract Net (`BDIAgent`, Temas 2 y 4):**
   - **Creencias (`creencias_manos_rivales`):** Deduce qué recursos tienen los rivales a partir de las tiradas públicas, construcciones, trueques y descartes.
   - **Intenciones persistentes (`intencion_actual`):** Mantiene un objetivo de construcción activo (`CITY`, `SETTLEMENT`, `ROAD` o `DEV_CARD`) protegiendo sus recursos reservados.
   - **Valoración de Recursos (`calcular_valor_recurso`) y Contract Net Protocol:** Asigna un valor numérico a cada recurso combinando **cuánto lo necesita para su intención** + **cuánto escasea en las manos de los jugadores según sus creencias**, proponiendo cambiar sus excedentes de **menor valor** por los recursos que necesita de **mayor valor**.
4. **Fase 3 — Inteligencia Maquiavélica y Teoría de Juegos (`MachiavellianBDIAgent`, Tema 5):**
   - **Embargo al líder (`_esta_en_embargo`):** Bloquea activamente cualquier trueque con rivales que tengan $\ge 8$ PV visibles (o amenaza equivalente con cartas de desarrollo ocultas), salvo que el intercambio permita al propio agente maquiavélico alcanzar su 10º PV y ganar en ese mismo turno.
   - **Penalización estratégica (`calcular_penalizacion_rival`):** Descuenta de la utilidad del trueque una penalización cuando el rival tiene 6–7 PV, va por delante en el marcador o creemos que busca Mineral/Trigo para completar una Ciudad.
   - **Adjudicación y ladrón anti-líder:** Adjudica los contratos de Contract Net al contratista con menos puntos de victoria y focaliza el ladrón sobre el jugador más cercano a los 10 PV.

---

## Requisitos y Ejecución

Solo requiere **Python 3.10+** y **`numpy`** (no necesita instalar `pygame` ni `tensorflow`).

Desde la carpeta `proyecto/`:

```powershell
# 1. Ejecutar 1 partida demostrativa de Fase 3 (1 Maquiavélico vs 3 Reactivos) con traza paso a paso
python run_mvp.py

# 2. Torneo asimétrico Fase 3: 1 Agente Maquiavélico vs 3 Reactivos
python run_mvp.py --mode 1maq --games 40 --seed 42

# 3. Torneo por parejas Fase 3: 2 Agentes Maquiavélicos vs 2 Reactivos
python run_mvp.py --mode fase3 --games 40 --seed 42

# 4. Duelo directo: 2 Maquiavélicos (Fase 3) vs 2 BDI puros (Fase 2)
python run_mvp.py --mode maq_vs_bdi --games 40 --seed 42

# 5. Ejecutar el Plan de Experimentación completo (los 5 escenarios x 100 partidas)
python run_experiments.py --games 100 --seed 42

# 6. Ejecutar la suite de 11 tests automatizados
python -m unittest discover -s tests -v
```

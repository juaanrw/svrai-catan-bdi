# Informe Técnico Final — SVRAI
## Coordinación y Negociación Multi-Agente en Entornos Competitivos con Información Imperfecta: Una Implementación BDI y Contract Net sobre Catán

---

## 1. Introducción y Fundamentación Teórica

El juego *Los Colonos de Catán* para 4 jugadores constituye un entorno **parcialmente observable, estocástico, secuencial, discreto y multi-agente competitivo** (Tema 1 de SVRAI). Aunque la victoria final es de suma cero (solo gana el primer agente en alcanzar **10 Puntos de Victoria**), la fase de comercio permite intercambios de suma no nula donde dos agentes mejoran simultáneamente sus manos.

El objetivo de este trabajo es demostrar empíricamente cómo la incorporación progresiva de:
1. **Arquitecturas reactivas/heurísticas** (Fase 1 - MVP, Tema 2),
2. **Estado mental deliberativo BDI (Creencias, Deseos e Intenciones) + Protocolo Contract Net con función de utilidad** (Fase 2, Temas 2 y 4), y
3. **Razonamiento estratégico de Teoría de Juegos ("Inteligencia Maquiavélica")** (Fase 3, Tema 5)

impacta en la tasa de victorias, la eficiencia de negociación, la sobrecarga comunicativa y la gestión de recursos frente a agentes reactivos ingenuos.

---

## 2. Arquitectura del Sistema y del Entorno

### 2.1. Motor de Simulación "Caja Negra" Headless (`svrai_catan/environment.py`)
Para evitar reinventar las reglas geométricas del tablero hexagonal, se ha integrado el framework open-source `catan-rl` exclusivamente como **validador de reglas y grafo**, abstrayendo por completo su interfaz gráfica (`pygame`) y descartando sus agentes originales. Además, se cachea la vista inmutable del tablero (`BoardView`) invalidándola únicamente cuando cambia el grafo o el ladrón, logrando velocidades de ~90–115 ms por partida completa.

```mermaid
flowchart LR
    subgraph Entorno["CatanSimulationEnvironment (Headless)"]
        Board["catanBoard + player (catan-rl)"]
        PerceptBuilder["Generador de Percepciones\n(Información Imperfecta)"]
        Channel["TradeChannel\n(FIPA-ACL / Contract Net)"]
    end

    subgraph Agente["Ciclo Percepción-Decisión-Acción"]
        P["perceive(Percept)"] --> D["decide() -> Action"]
    end

    Board --> PerceptBuilder
    PerceptBuilder -- "Percept (sin manos rivales)" --> P
    D -- "Action / CFP" --> Entorno
    Channel <-->|"CFP / PROPOSE / REFUSE / AWARD"| Agente
```

### 2.2. Garantía de Información Imperfecta (`svrai_catan/percepts.py`)
El entorno jamás entrega referencias de los objetos `player` rivales a los agentes. Cada agente recibe un objeto inmutable `Percept` que contiene:
- **`self_state`:** su mano privada exacta de recursos y sus cartas de desarrollo.
- **`public_players`:** únicamente la información pública de los otros 3 jugadores (puntos de victoria visibles, número **total** de cartas de recurso sin desglosar tipos, número de cartas de desarrollo ocultas, caballeros jugados y longitud de carretera).
- **`recent_events`:** flujo de eventos públicos ocurridos en la mesa (tiradas de dados, recolección de recursos por hexágono, construcciones, trueques, monopolios y descartes).

---

## 3. Evolución Incremental de los Agentes (Fases 1, 2 y 3)

### 3.1. Fase 1 (MVP): Agente Base Reactivo (`ReactiveHeuristicAgent`)
Implementado en `svrai_catan/agents/reactive_agent.py`. Carece de memoria de creencias y de intenciones persistentes:
- **Construcción espacial heurística:** selecciona vértices según la suma estática de probabilidad de dados ($\text{pips} \in [1, 5]$ sobre 36) y extiende caminos hacia intersecciones colonizables inmediatas.
- **Comercio reactivo ingenuo 1x1:** busca equilibrar su mano de forma inmediata. Si tiene $0$ unidades de un recurso y $\ge 2$ de otro, propone o acepta el intercambio `1x1` sin distinguir la escasez de los recursos ni evaluar cuántos puntos de victoria tiene el rival.

### 3.2. Fase 2: Agente Deliberativo BDI + Contract Net (`BDIAgent`)
Implementado en `svrai_catan/agents/bdi_agent.py`. Añade la capa deliberativa BDI y la valoración cuantitativa de recursos:

1. **Creencias (`creencias_manos_rivales`):**  
   En cada llamada a `perceive(percept)`, procesa los eventos públicos (`RESOURCES_PRODUCED`, `BUILT_*`, `BANK_TRADE`, `PLAYER_TRADE`, `CARDS_DISCARDED`, `PLAYED_MONOPOLY`, `ROBBER_MOVED`) para mantener una estimación $\hat{H}_{j}(r)$ de cuántas cartas de cada recurso $r$ posee cada rival $j$, normalizada con el tamaño público total de su mano.
2. **Deseos e Intenciones Persistentes (`intencion_actual`):**  
   Se compromete con un hito de construcción (`CITY`, `SETTLEMENT`, `ROAD` o `DEV_CARD`) durante `GamePhase.TURN_PLAY` y mantiene esa intención mientras siga siendo viable en el tablero, protegiendo las cartas reservadas para dicho plan (incluyendo reservar `1 WHEAT` y `1 SHEEP` cuando construye un `ROAD` destinado a abrir hueco para un poblado).
3. **Función de Valoración de Recursos (`calcular_valor_recurso`):**  
   Cada recurso $r \in \{\text{BRICK}, \text{WOOD}, \text{WHEAT}, \text{SHEEP}, \text{ORE}\}$ recibe un valor dinámico:
   $$\text{Valor}(r) = \text{Valor}_{\text{Necesidad}}(r) + \frac{2.5}{1.0 + \text{TotalEnManosCreído}(r)}$$
   donde $\text{Valor}_{\text{Necesidad}}(r)$ asigna:
   - $6.5 \text{ a } 8.0$ si el recurso falta para completar la `intencion_actual` ($+1.5$ si solo falta $1$ unidad).
   - $5.0$ si forma parte de la reserva exacta de la `intencion_actual` (protegido frente a trueques y descartes).
   - $0.4 \text{ a } 2.8$ si es un recurso excedente (decreciendo cuantas más copias repetidas se acumulan en la mano).
4. **Protocolo Contract Net (`TradeChannel`) y Uso Integral de Creencias:**
   - **Rol *Manager* (Iniciador):** ordena sus excedentes de **menor a mayor valor** y solicita los recursos que le faltan de **mayor a menor valor**, priorizando aquellos que según sus creencias algún rival posee.
   - **Rol *Contractor* (Receptor):** ante un `[cfp]`, calcula la utilidad neta $U = \text{Valor}(r_{\text{recibo}}) - \text{Valor}(r_{\text{entrego}})$ y solo emite `[propose]` si no rompe su reserva de intención y $U \ge 1.5$.
   - **Descarte, Ladrón y Cartas de Desarrollo:** reutiliza `calcular_valor_recurso` (recalculando dinámicamente en cada descarte) y `creencias_manos_rivales` para jugar *Invento*, *Monopolio*, *Caballero* y mover el ladrón.

### 3.3. Fase 3: Inteligencia Maquiavélica y Teoría de Juegos (`MachiavellianBDIAgent`)
Implementado en `svrai_catan/agents/machiavellian_agent.py`. Introduce razonamiento competitivo sobre el marcador global:
1. **Embargo comercial al líder (`_esta_en_embargo`):** si el emisor de un `[cfp]` tiene $\ge 8$ PV visibles (o $\ge 7$ PV visibles más $\ge 2$ cartas de desarrollo ocultas), el agente maquiavélico rechaza activamente el trueque (`[refuse]`) aunque la utilidad local de recursos sea positiva.
2. **Penalización estratégica (`calcular_penalizacion_rival`):** cuando un rival entra en zona crítica ($7$ PV), va por delante en el marcador o nuestras creencias indican que el recurso solicitado le completaría una Ciudad (`ORE`/`WHEAT`), se descuenta una penalización de la utilidad:
   $$U_{\text{estratégica}} = \text{Valor}(r_{\text{recibo}}) - \text{Valor}(r_{\text{entrego}}) - \text{PenalizaciónRival}(\text{emisor})$$
3. **Adjudicación (*Award*) y Ladrón Anti-Líder:** cuando varios contratistas responden `[propose]`, adjudica el intercambio al contratista fuera de embargo con menos puntos de victoria; si solo responde un rival en embargo, únicamente acepta en su propio turno si ese recurso completa inmediatamente su construcción actual (`_trueque_completa_intencion`). Al mover el ladrón (con un `7` o jugando un *Caballero*), prioriza bloquear y robar al jugador más cercano a los 10 PV.

---

## 4. Resultados Experimentales y Análisis

Se ejecutó la batería experimental automatizada de **100 partidas por escenario (500 partidas totales)** mediante `python run_experiments.py --games 100 --seed 42`, rotando el orden de salida de los 4 asientos en cada partida para eliminar el sesgo de turno inicial.

### 4.1. Comparativa Exacta de las 4 Métricas Objetivas (100 partidas / escenario, `seed=42`)

| Escenario Experimental | Configuración de la Mesa (4 Jugadores) | Victorias Agente(s) Evaluado(s) (vs. 25.0% azar) | Victorias Rival(es) | PV Medio (Evaluado vs. Rival) | Eficiencia Negociación (Acept. / Inic.) | Mensajes ACL / Turno Comercial | Cartas Perdidas por '7' / Partida |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **1. Baseline (Fase 1 MVP)** | 4 `ReactiveMVP` | — | **25.0%** / agente | 6.81 | 9.2% | 18.82 | 40.0 |
| **2. Asimétrico Fase 2** | 1 `BDIAgent` vs. 3 `ReactiveMVP` | **36.0%** (36/100) | **21.3%** / agente (64/100) | **7.56** vs. 6.84 | 11.9% | 17.68 | 24.6 |
| **3. Asimétrico Fase 3** | 1 `MachiavellianBDI` vs. 3 `ReactiveMVP` | **37.0%** (37/100) | **21.0%** / agente (63/100) | **7.75** vs. 6.86 | 11.6% | 17.70 | 23.6 |
| **4. Parejas Fase 3** | 2 `MachiavellianBDI` vs. 2 `ReactiveMVP` | **63.0%** total (**31.5%** / ag.) | **37.0%** total (**18.5%** / ag.) | **7.71** vs. 6.87 | 13.5% | 16.80 | 19.4 |
| **5. Duelo Directo (Fase 3 vs. 2)** | 2 `MachiavellianBDI` vs. 2 `BDIAgent` | **37.0%** total (**18.5%** / ag.) | **63.0%** total (**31.5%** / ag.) | 7.12 vs. **7.58** | 15.5% | 15.17 | 17.4 |

### 4.2. Discusión de Hallazgos Clave

1. **Superioridad clara frente a agentes reactivos ingenuos (Escenarios 2, 3 y 4):**  
   - En mesas **1 contra 3**, tanto `BDIAgent` (**36.0%**) como `MachiavellianBDIAgent` (**37.0%**) superan ampliamente el **25.0%** esperado por azar y casi duplican la tasa individual de los agentes reactivos (**21.0%–21.3%**), alcanzando `MachiavellianBDIAgent` el mayor promedio de puntos de victoria de todo el estudio (**7.75 PV**).
   - En mesas **2 contra 2** (Escenario 4), la pareja maquiavélica gana el **63.0%** de las partidas frente al **37.0%** de los agentes reactivos (**31.5%** frente a **18.5%** por asiento).
2. **Eficiencia de negociación y reducción de sobrecarga comunicativa:**  
   Gracias a `creencias_manos_rivales`, los agentes BDI evitan pedir recursos inexistentes en la mesa. La tasa de aceptación sube del **9.2%** (baseline reactivo) hasta el **15.5%** (Escenario 5), mientras que la sobrecarga cae de **18.82** a **15.17 mensajes ACL por turno comercial**.
3. **Eficacia frente a la regla del ladrón ('7'):**  
   La combinación de comercio dirigido, reserva de cartas clave y descarte recalculado dinámicamente reduce las pérdidas por descarte de **40.0 cartas/partida** en el baseline reactivo a **17.4–23.6 cartas/partida** (hasta un **56% menos** de pérdidas por el ladrón).
4. **Fenómeno de Teoría de Juegos en el Duelo Directo (Escenario 5: efecto *free-rider* / coalición comercial):**  
   El Escenario 5 arroja una conclusión muy reveladora desde el Tema 5 (Teoría de Juegos): cuando se enfrentan 2 `MachiavellianBDI` contra 2 `BDIAgent` sin embargo, los agentes maquiavélicos ejecutan **1.830 bloqueos comerciales** (18.3 por partida) y cierran menos intercambios (967–1.011 frente a 1.066–1.104). Mientras los maquiavélicos se autoexcluyen del mercado ante cualquier rival en 7–8 PV, los 2 `BDIAgent` siguen comerciando libremente entre sí (*coalición implícita* / problema del *free-rider*), acelerando su acceso a Ciudades y ganando el **63.0%** del duelo. Esto demuestra empíricamente que un embargo comercial unilateral solo es dominante cuando los demás participantes no tienen socios alternativos igual de eficientes o cuando el embargo se coordina entre varios agentes.

---

## 5. Instrucciones de Reproducción

Desde el directorio `proyecto/`:

```powershell
# 1. Ejecutar toda la suite de 11 tests unitarios (Fases 1, 2 y 3)
python -m unittest discover -s tests -v

# 2. Reproducir exactamente la tabla de 500 partidas del informe (~50 segundos)
python run_experiments.py --games 100 --seed 42

# 3. Ejecutar torneos específicos por consola
python run_mvp.py --mode 1maq --games 100 --seed 42
python run_mvp.py --mode fase3 --games 100 --seed 42
python run_mvp.py --mode maq_vs_bdi --games 100 --seed 42
```

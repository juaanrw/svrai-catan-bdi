# Informe Técnico Final — SVRAI
## Coordinación y Negociación Multi-Agente en Entornos Competitivos con Información Imperfecta: Una Implementación BDI y Contract Net sobre Catán

---

## 1. Introducción y Fundamentación Teórica

El juego *Los Colonos de Catán* para 4 jugadores constituye un entorno **parcialmente observable, estocástico, secuencial, discreto y multi-agente competitivo** (Tema 1 de SVRAI). Aunque la victoria final es de suma cero (solo gana el primer agente en alcanzar **10 Puntos de Victoria**), la fase de comercio permite intercambios de suma no nula donde dos agentes mejoran simultáneamente sus manos.

El objetivo de este trabajo es demostrar empíricamente cómo la incorporación progresiva de:
1. **Arquitecturas reactivas/heurísticas** (Fase 1 - MVP, Tema 2),
2. **Estado mental deliberativo BDI (Creencias, Deseos e Intenciones) + Protocolo Contract Net con función de utilidad** (Fase 2, Temas 2 y 4), y
3. **Razonamiento estratégico de Teoría de Juegos ("Inteligencia Maquiavélica")** (Fase 3, Tema 5)

incrementa la tasa de victorias y la eficacia en el uso de recursos frente a agentes reactivos ingenuos.

---

## 2. Arquitectura del Sistema y del Entorno

### 2.1. Motor de Simulación "Caja Negra" Headless (`environment.py`)
Para evitar reinventar las reglas geométricas del tablero hexagonal, se ha integrado el framework open-source `catan-rl` exclusivamente como **validador de reglas y grafo**, abstrayendo por completo su interfaz gráfica (`pygame`) y descartando sus agentes originales:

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

### 2.2. Garantía de Información Imperfecta (`percepts.py`)
El entorno jamás entrega referencias de los objetos `player` rivales a los agentes. Cada agente recibe un objeto inmutable `Percept` que contiene:
- **`self_state`:** su mano privada exacta de recursos y sus cartas de desarrollo.
- **`public_players`:** únicamente la información pública de los otros 3 jugadores (puntos de victoria visibles, número **total** de cartas de recurso sin desglosar tipos, número de cartas de desarrollo ocultas, caballeros jugados y longitud de carretera).
- **`recent_events`:** flujo de eventos públicos ocurridos en la mesa (tiradas de dados, recolección de recursos por hexágono, construcciones, trueques y descartes).

---

## 3. Evolución Incremental de los Agentes (Fases 1, 2 y 3)

### 3.1. Fase 1 (MVP): Agente Base Reactivo (`ReactiveHeuristicAgent`)
Implementado en `svrai_catan/agents/reactive_agent.py`. Carece de memoria de creencias y de intenciones persistentes:
- **Construcción espacial heurística:** selecciona vértices según la suma estática de probabilidad de dados ($\text{pips} \in [1, 5]$ sobre 36) y extiende caminos hacia intersecciones colonizables inmediatas.
- **Comercio reactivo ingenuo 1x1:** busca equilibrar su mano de forma inmediata. Si tiene $0$ unidades de un recurso y $\ge 2$ de otro, propone o acepta el intercambio `1x1` sin distinguir la escasez de los recursos ni evaluar cuántos puntos de victoria tiene el rival.

### 3.2. Fase 2: Agente Deliberativo BDI + Contract Net (`BDIAgent`)
Implementado en `svrai_catan/agents/bdi_agent.py`. Añade la capa deliberativa BDI y la valoración cuantitativa de recursos:

1. **Creencias (`creencias_manos_rivales`):**  
   En cada llamada a `perceive(percept)`, procesa los eventos públicos (`RESOURCES_PRODUCED`, `BUILT_*`, `BANK_TRADE`, `PLAYER_TRADE`, `CARDS_DISCARDED`, `ROBBER_MOVED`) para mantener una estimación $\hat{H}_{j}(r)$ de cuántas cartas de cada recurso $r$ posee cada rival $j$, normalizada con el tamaño público total de su mano.
2. **Deseos e Intenciones Persistentes (`intencion_actual`):**  
   Se compromete con un hito de construcción (`CITY`, `SETTLEMENT`, `ROAD` o `DEV_CARD`) y mantiene esa intención mientras siga siendo viable en el tablero, protegiendo las cartas reservadas para dicho plan (incluyendo reservar `1 WHEAT` y `1 SHEEP` cuando construye un `ROAD` destinado a abrir hueco para un poblado).
3. **Función de Valoración de Recursos (`calcular_valor_recurso`):**  
   Cada recurso $r \in \{\text{BRICK}, \text{WOOD}, \text{WHEAT}, \text{SHEEP}, \text{ORE}\}$ recibe un valor dinámico:
   $$\text{Valor}(r) = \text{Valor}_{\text{Necesidad}}(r) + \frac{2.5}{1.0 + \text{TotalEnManosCreído}(r)}$$
   donde $\text{Valor}_{\text{Necesidad}}(r)$ asigna:
   - $6.5 \text{ a } 8.0$ si el recurso falta para completar la `intencion_actual`.
   - $5.0$ si forma parte de la reserva exacta de la `intencion_actual` (protegido frente a trueques).
   - $0.4 \text{ a } 2.8$ si es un recurso excedente (decreciendo cuantas más copias repetidas se acumulan en la mano).
4. **Protocolo Contract Net (`TradeChannel`):**
   - **Rol *Manager* (Iniciador):** ordena sus excedentes de **menor a mayor valor** y solicita los recursos que le faltan de **mayor a menor valor**, priorizando aquellos que según sus creencias algún rival posee.
   - **Rol *Contractor* (Receptor):** ante un `[cfp]`, calcula la utilidad neta $U = \text{Valor}(r_{\text{recibo}}) - \text{Valor}(r_{\text{entrego}})$ y solo emite `[propose]` si no rompe su reserva de intención y $U \ge 1.5$.

### 3.3. Fase 3: Inteligencia Maquiavélica y Teoría de Juegos (`MachiavellianBDIAgent`)
Implementado en `svrai_catan/agents/machiavellian_agent.py`. Introduce razonamiento competitivo sobre el marcador global:
1. **Embargo comercial al líder (`_esta_en_embargo`):** si el emisor de un `[cfp]` tiene $\ge 8$ PV visibles (o $\ge 7$ PV visibles más $\ge 2$ cartas de desarrollo ocultas), el agente maquiavélico rechaza activamente el trueque (`[refuse]`) aunque la utilidad local de recursos sea positiva.
2. **Penalización estratégica (`calcular_penalizacion_rival`):** cuando un rival entra en zona crítica ($7$ PV), va por delante en el marcador o nuestras creencias indican que el recurso solicitado le completaría una Ciudad (`ORE`/`WHEAT`), se descuenta una penalización de la utilidad:
   $$U_{\text{estratégica}} = \text{Valor}(r_{\text{recibo}}) - \text{Valor}(r_{\text{entrego}}) - \text{PenalizaciónRival}(\text{emisor})$$
3. **Adjudicación (*Award*) y Ladrón Anti-Líder:** cuando varios contratistas responden `[propose]`, adjudica el intercambio al contratista fuera de embargo con menos puntos de victoria (y solo acepta comerciar con un rival en embargo en su propio turno si ese intercambio le otorga el 10º PV de victoria inmediata). Al mover el ladrón, prioriza bloquear y robar al jugador más cercano a los 10 PV.

---

## 4. Resultados Experimentales y Análisis

Se ejecutó la batería experimental automatizada (`python run_experiments.py`) rotando el orden de salida de los 4 asientos en todas las partidas para eliminar cualquier sesgo del turno inicial.

### 4.1. Comparativa de Tasa de Victorias y Métricas Objetivas

| Escenario Experimental | Configuración de la Mesa (4 Jugadores) | Tasa de Victoria por Agente Inteligente (vs. 25.0% azar) | Tasa de Victoria por Agente Base/Rival | Eficiencia de Negociación (Aceptadas / Iniciadas) | Mensajes ACL / Turno Comercial | Cartas Perdidas por Descarte ('7') / Partida |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **1. Baseline (Fase 1 MVP)** | 4 `ReactiveMVP` | — | **25.0%** / agente | 9.1% | 19.29 | 34.2 |
| **2. Asimétrico Fase 2** | 1 `BDIAgent` vs. 3 `ReactiveMVP` | **33.3% – 41.7%** / agente | **19.4% – 22.2%** / agente | 12.0% | 17.73 | 19.2 |
| **3. Asimétrico Fase 3** | 1 `MachiavellianBDI` vs. 3 `ReactiveMVP` | **33.3% – 37.5%** / agente | **20.8% – 22.2%** / agente | 11.6% | 17.62 | 22.1 |
| **4. Duelo Directo (Fase 3 vs. Fase 2)** | 2 `MachiavellianBDI` vs. 2 `BDIAgent` | **27.1% – 33.3%** / agente (**54.2% – 66.7%** grupo) | **16.7% – 22.9%** / agente (**33.3% – 45.8%** grupo) | 15.5% | 14.79 | 15.9 |

### 4.2. Discusión de Hallazgos Clave

1. **Superioridad del Agente Inteligente en Mesas Asimétricas (1 vs. 3):**  
   Cuando un único agente deliberativo (`BDIAgent` o `MachiavellianBDIAgent`) se enfrenta a 3 agentes reactivos ingenuos, alcanza consistentemente entre un **33.3% y un 41.7% de victorias** (frente al **25.0%** esperado por azar y al **~20–22%** que obtiene de media cada agente reactivo). El agente inteligente aprovecha la falta de valoración de escasez de los agentes reactivos para cambiar sus recursos excedentes abundantes por recursos críticos (`ORE` y `WHEAT`) con los que construye Ciudades antes que el resto.
2. **Mejora en la Eficiencia de Negociación y Reducción de Sobrecarga de Mensajes:**  
   Gracias al modelo de creencias `creencias_manos_rivales`, los agentes BDI priorizan pedir recursos que realmente existen en las manos de los otros jugadores. Esto eleva la tasa de aceptación de propuestas del **9.1%** (en el baseline reactivo) hasta el **12.0%–15.5%**, reduciendo la sobrecarga de mensajes de **19.29** a **14.79 mensajes ACL por turno comercial**.
3. **Eficacia de Recursos frente a la Regla del Ladrón ('7'):**  
   La gestión deliberativa de excedentes (comercio dirigido hacia la intención activa, uso de puertos/banca al acumular 6+ cartas y descarte selectivo de las cartas de menor valor) reduce las cartas perdidas por descarte de **34.2 cartas/partida** en el escenario reactivo a **15.9–19.2 cartas/partida** en los escenarios con agentes BDI (casi un **50% menos de pérdidas por el ladrón**).
4. **Efecto *Free-Rider* vs. Ventaja del Bloqueo Maquiavélico (Teoría de Juegos):**  
   Un hallazgo experimental especialmente interesante desde el Tema 5 (Teoría de Juegos) es comparar los escenarios 3/4 frente al escenario 5:
   - En una mesa donde **3 jugadores son ingenuos**, si el único agente maquiavélico bloquea demasiado pronto a un líder, los otros agentes reactivos ignoran el embargo y comercian con el líder igualmente (*problema del polizón o free-rider*). Por ello, calibrar el embargo exclusivamente a la recta final ($\ge 8$ PV) resulta fundamental.
   - Cuando se enfrentan directamente **2 Agentes Maquiavélicos (Fase 3) contra 2 Agentes BDI puros (Fase 2)** (Escenario 5), los agentes maquiavélicos ganan entre el **54.2% y el 66.7% de las partidas** (realizando ~14 bloqueos estratégicos por partida), demostrando que a igualdad de capacidad deliberativa BDI, bloquear los intercambios de rivales cercanos a 10 PV y focalizar el ladrón sobre el líder otorga una ventaja competitiva decisiva.

---

## 5. Instrucciones de Reproducción

Desde el directorio `proyecto/`:

```powershell
# 1. Ejecutar toda la suite de tests unitarios (Fases 1, 2 y 3)
python -m unittest discover -s tests -v

# 2. Reproducir los 5 escenarios del Plan de Experimentación
python run_experiments.py --games 24 --seed 42

# 3. Ejecutar torneos específicos por consola
python run_mvp.py --mode 1maq --games 40 --seed 42
python run_mvp.py --mode maq_vs_bdi --games 40 --seed 42
```

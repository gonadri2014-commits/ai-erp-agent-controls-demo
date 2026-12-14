# Agente de IA sobre un ERP: los controles que necesita finanzas

[English](README.md)

Un ejemplo chico y ejecutable de un agente de IA que clasifica líneas del
extracto bancario y propone asientos en un ERP, armado alrededor de los
controles que pediría un equipo de finanzas y su auditoría. Todos los datos
son inventados. El ERP está simulado en memoria, así que corre sin conexión en
pocos segundos y sin clave de API.

## El problema de negocio

Los proveedores de ERP ya permiten que agentes de IA trabajen dentro del mayor
a través de servidores MCP y conectores. Eso hace fácil que un agente registre
comisiones bancarias, intereses o cobranzas. También abre preguntas que una
demo de "el agente registró el asiento" no responde:

- **¿Quién lo aprobó?** Si el agente usa un usuario con permiso para
  contabilizar, el agente prepara y aprueba a la vez.
- **¿Qué hizo el agente, y por qué, cuando pregunta la auditoría?** Los logs de
  los conectores duran poco. Al momento de escribir esto, el AI Connector
  Service de NetSuite conserva su log de ejecución 21 días en producción (7 en
  sandbox). El cambio queda en las notas del sistema, pero a nombre del usuario
  cuyo rol usó el agente y sin el razonamiento. La auditoría de cierre llega
  meses después.
- **¿Qué pasa si reintenta?** Un timeout después de escribir y el agente
  registra dos veces la misma línea.
- **¿Quién puede cambiar permisos?** Un administrador que asigna roles también
  puede asignarse uno a sí mismo, y un intento rechazado no suele dejar rastro
  que la auditoría pueda leer.
- **¿Cuánto cuesta?** Los tokens del modelo son una factura. Algunos servidores
  MCP de ERP miden cada llamada por separado (el servidor MCP de Dynamics 365
  ERP indica 0,1 créditos por llamada para agentes armados fuera de Copilot
  Studio).

Las cifras de los proveedores son a diciembre de 2026. Conviene revisar la
documentación vigente antes de usarlas.

## Qué hace el ejemplo

```mermaid
flowchart LR
    B[Líneas del banco<br/>CSV] --> A[Agente<br/>rol: ai_agent]
    A -->|línea + plan de cuentas| M[Modelo<br/>mock o API de Claude]
    M -->|propuesta en JSON| V{Validar}
    V -->|inválida, dudosa<br/>o a cuenta transitoria| H[Revisión manual]
    V -->|ok| E[(ERP simulado)]
    A -. clave de idempotencia .-> E
    E -->|asiento propuesto| R[Analista contable<br/>rol: gl_analyst]
    R -->|aprueba / rechaza| E
    A --> L[[Log de auditoría externo<br/>cadena de hashes, sin vencimiento]]
    R --> L
    U[Administrador de sistemas<br/>rol: admin] -->|asigna o cambia roles| E
    E -->|intentos rechazados,<br/>cambios de rol| L
    L --> X[Reporte para auditoría<br/>CSV]
    A --> C[Medidor de costo<br/>tokens + llamadas al ERP]
```

Cinco controles, cada uno en su módulo:

| Control | Dónde | Qué hace |
|---|---|---|
| Rol propio, solo propone | `erp.py` | El rol del agente puede leer cuentas y proponer asientos. Solo el rol del analista puede contabilizar. Además el ERP rechaza que apruebe quien propuso el asiento, tenga el rol que tenga. |
| Usuarios y roles | `erp.py` | Cuatro roles: quien prepara (`ai_agent`), quien aprueba (`gl_analyst`), `admin` y `auditor` de solo lectura. Solo un administrador asigna o cambia roles, y nunca el propio. Cada intento rechazado queda en el log de auditoría con el usuario y el rol. |
| Log de auditoría externo | `audit.py` | Archivo JSON Lines de solo agregado, fuera del ERP. Cada registro guarda el hash del anterior, así que si se edita o se borra uno, la cadena se rompe. Registra quién hizo qué, cuándo y con qué rol: la respuesta del modelo, el fundamento, cada decisión, los intentos rechazados y los cambios de rol. `--verify` controla la cadena y cada corrida deja un CSV para la auditoría. |
| Clave de idempotencia | `idempotency.py`, `erp.py` | Cada escritura lleva una clave armada con la línea de origen y la acción. Si llega de nuevo la misma clave, el ERP devuelve el asiento existente en lugar de crear otro. |
| Costo por llamada | `cost.py` | Cuenta por separado los tokens del modelo y las llamadas al ERP. Los precios son parámetros, no constantes. |

El agente nunca confía en el texto del modelo. `agent.py` verifica que la
respuesta sea JSON, que las dos cuentas existan, que la caja se mueva en el
sentido de la línea del banco y que el importe coincida exactamente. Lo que no
pasa esos controles, o vuelve con baja confianza, va a una persona y no al ERP.

## Cómo correrlo

Python 3.11 o posterior. El modo por defecto no necesita paquetes.

```bash
git clone https://github.com/gonadri2014-commits/ai-erp-agent-controls-demo.git
cd ai-erp-agent-controls-demo
python3 -m erp_agent_demo
```

Salida (el programa imprime en inglés):

```text
1. Users and roles at the start (recorded in the audit log)
   agent.bank-recon   ai_agent    accounts.read, journal.propose
   gl.analyst         gl_analyst  accounts.read, journal.approve
   it.admin           admin       users.manage

2. The agent reads 8 unbooked bank lines (model: mock)
   B-001        -25.00  proposed JE-0001: Dr 6100 / Cr 1010
   B-002        412.37  proposed JE-0002: Dr 1010 / Cr 7100
   B-003        -15.00  proposed JE-0003: Dr 6100 / Cr 1010
   B-004     12,450.00  proposed JE-0004: Dr 1010 / Cr 1200
   B-005    -38,200.00  proposed JE-0005: Dr 2100 / Cr 1010
   B-006       -132.80  proposed JE-0006: Dr 7200 / Cr 1010
   B-007     -2,000.00  to manual review: low confidence (0.30): The description does not identify the counterparty or the purpose.
   B-008     -1,500.00  to manual review: low confidence (0.45): Loan payment: the split between principal and interest is not on the bank line.

3. A network error makes the agent run B-001 again
   B-001: already_proposed as JE-0001, entries in the ERP: 6

4. The analyst reviews the proposals
   B-001: JE-0001 posted by gl.analyst
   B-002: JE-0002 posted by gl.analyst
   B-003: JE-0003 posted by gl.analyst
   B-004: JE-0004 posted by gl.analyst
   B-005: JE-0005 rejected by gl.analyst
   B-006: JE-0006 posted by gl.analyst

5. Access controls at work
   agent.bank-recon tries to approve JE-0001: denied, agent.bank-recon (ai_agent) lacks journal.approve
   it.admin tries to make itself an approver: denied, it.admin cannot change their own access
   it.admin gives ext.auditor the read-only auditor role: done

6. Posted balances (debit positive)
   1010 Cash - operating account        12,689.57
   1200 Accounts receivable            -12,450.00
   6100 Bank fees                           40.00
   7100 Interest income                   -412.37
   7200 Foreign exchange loss              132.80

7. 30 days later, when the auditors ask
   ERP execution log (21-day retention): 13 records, now 0
   External audit log: 28 records, chain intact
   Auditor report: 19 rows (approvals 5, rejections 1, denied attempts 2, access changes 1)

8. What the run consumed
   Model calls: 9 (1612 input tokens, 438 output tokens), model cost USD 0.0000
   ERP calls: 16, ERP credits: 1.6

Audit log written to out/audit_log.jsonl
Auditor report written to out/auditor_report.csv
```

Qué mirar:

- **B-005** es sueldos. El agente lo propuso y el analista lo rechazó porque los
  sueldos se registran desde el asiento de nómina. Nunca llegó al mayor.
- **B-007 y B-008** fueron a una persona. El modelo no pudo identificar la
  transferencia ni separar capital e intereses del préstamo.
- **Paso 3**: el reintento devuelve el asiento que ya existe. El ERP sigue con 6
  asientos.
- **Paso 5**: el agente intenta aprobar su propia propuesta y el administrador
  intenta darse permiso de aprobación. Los dos intentos se rechazan y quedan
  registrados.
- **Paso 7**: a los 30 días el log propio del ERP está vacío. El log externo
  todavía responde qué hizo el agente, por qué, quién lo aprobó y quién intentó
  algo que no tenía permitido.

En `out/audit_log.jsonl` se puede leer cada paso, y en `out/auditor_report.csv`
la misma historia en formato de tabla. Para controlar que nadie editó el log:

```bash
python3 -m erp_agent_demo --verify out/audit_log.jsonl
```

La demo arranca un log nuevo en cada corrida.

### Con un modelo real

El modelo está detrás de una interfaz chica (`ModelClient` en `llm.py`), así
que otro proveedor se agrega con una clase. El ejemplo incluye la API de Claude:

```bash
pip install anthropic
ant auth login            # o definir ANTHROPIC_API_KEY
export LLM_MODEL=<ID del modelo según la documentación del proveedor>
python3 -m erp_agent_demo --provider anthropic
```

Para ver el costo del modelo en USD, definir `MODEL_INPUT_USD_PER_MTOK` y
`MODEL_OUTPUT_USD_PER_MTOK` con la lista de precios del proveedor.
`ERP_CREDITS_PER_CALL` vale 0,1 por defecto. `.env.example` lista las variables;
se definen en la terminal.

## Tests

```bash
pip install pytest
python3 -m pytest
```

Cubren permisos y segregación de funciones, la administración de usuarios y
el registro de intentos rechazados, el reporte para auditoría, reintentos sin
duplicar, asientos
rechazados que no afectan saldos, alteración del log de auditoría, el
vencimiento a 21 días, cada control sobre la respuesta del modelo, el paso de
revisión, el conteo de costos y una corrida completa con los datos de ejemplo.

## Estructura

```text
erp_agent_demo/
  agent.py        consulta al modelo, valida la respuesta, propone el asiento
  erp.py          ERP simulado: usuarios y roles, segregación de funciones, escrituras idempotentes
  audit.py        log de auditoría externo con cadena de hashes, control y reporte
  review.py       paso del analista: aprobar o rechazar
  idempotency.py  claves de idempotencia
  cost.py         tokens y llamadas al ERP
  llm.py          modelo simulado y cliente de la API de Claude
  runner.py       corre el circuito completo y lo imprime
data/sample/      plan de cuentas, usuarios, líneas del banco y decisiones, todo inventado
tests/            tests con pytest
```

## Límites

Es un ejemplo de los controles, no un conector. Una integración real llamaría
al servidor MCP o a la API del ERP, firmaría el log de auditoría o lo guardaría
en un almacenamiento de una sola escritura, y guardaría las claves de
idempotencia en el propio ERP (por ejemplo en un campo de ID externo). El
modelo simulado usa reglas por palabra clave para que la corrida sea
repetible.

## Licencia

MIT. Ver [LICENSE](LICENSE).

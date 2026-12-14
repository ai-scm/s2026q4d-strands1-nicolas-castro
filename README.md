# Agente de viajes con Strands Agents + Amazon Bedrock

Lab de AWS Skill Builder **SPL-DY-300-MLSTRS-1**: un agente de IA que busca vuelos, consulta el clima real, recuerda la conversación y responde con información privada de la empresa (RAG).

## Arquitectura

```
Usuario (aws lambda invoke)
        │
        ▼
AWS Lambda ── handler()
        │
        ▼
Strands Agent (orquesta el loop) ◄──► Amazon Bedrock: Nova Lite (el modelo)
        │                         ◄──► DynamoDB (historial de la sesión)
        │
        ├── flight_search  → vuelos de prueba (datos fijos)
        ├── http_request   → API del clima (api.weather.gov)
        └── retrieve       → Bedrock Knowledge Base (S3 + S3 Vectors)
```

| Servicio | Para qué se usó |
|---|---|
| AWS SAM / CloudFormation | Infraestructura como código (Lambda, DynamoDB y permisos) |
| AWS Lambda | Ejecutar el agente |
| Strands Agents SDK | Crear el agente y manejar el loop entre el modelo y las tools |
| Amazon Bedrock (Nova Lite) | Modelo de lenguaje que decide qué hacer |
| Amazon Bedrock (Titan Embeddings V2) | Convertir texto en vectores |
| Bedrock Knowledge Bases | RAG sobre los documentos privados |
| Amazon S3 / S3 Vectors | Documento original / vectores |
| Amazon DynamoDB | Memoria de la conversación por `session_id` |

---

## 0. Requisitos (Ubuntu)

```bash
# Python 3.11 (al lado del Python del sistema) y entorno virtual
uv python install 3.11
uv venv ~/strands-venv --python 3.11
source ~/strands-venv/bin/activate
uv pip install strands-agents strands-agents-tools boto3

# AWS CLI v2
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o awscliv2.zip
unzip -o -q awscliv2.zip && sudo ./aws/install --update

# AWS SAM CLI
curl -L https://github.com/aws/aws-sam-cli/releases/latest/download/aws-sam-cli-linux-x86_64.zip -o sam.zip
unzip -o -q sam.zip -d sam-installation && sudo ./sam-installation/install --update

# Credenciales (usuario IAM con Access Key)
aws configure          # región: la región de origen de tu cuenta (en este caso us-east-2)
aws sts get-caller-identity
```

> **Nota:** las cuentas nuevas de AWS creadas con el nuevo registro quedan limitadas a una región de origen. Si al desplegar sale `explicit deny in a service control policy`, revisa tu región en **settings.aws.com → Projects → Additional info** y úsala en lugar de `us-east-1`.

Configuración de la CLI para invocar Lambda:

```bash
aws configure set cli_binary_format raw-in-base64-out
aws configure set cli_pager ""
```

---

## 1. Agente básico desplegado en Lambda

Estructura del proyecto:

```
strands-travel-agent/
├── template.yaml          # IaC con SAM
└── src/
    ├── lambda_function.py # código del agente
    └── requirements.txt
```

`src/requirements.txt`:

```
strands-agents
strands-agents-tools
boto3
pillow==11.3.0
```

> `pillow==11.3.0` se fijó porque la versión más reciente no tenía un paquete compatible con Lambda en Python 3.11 y `sam build` fallaba.

El agente tiene un system prompt, el modelo `us.amazon.nova-lite-v1:0` y una tool propia, `flight_search`, con vuelos fijos.

```bash
sam build
sam deploy --guided    # stack: strands-travel-agent-stack, región: us-east-2
```

## 2. Integración con una API externa (clima)

Se agregó la tool prediseñada `http_request` y se le explicó en el system prompt cómo consultar la API del National Weather Service (`/points/{lat},{lon}` → URL del pronóstico).

```python
from strands_tools import http_request
tools=[flight_search, http_request]
```

```bash
sam build && sam deploy
```

## 3. Memoria de conversación con DynamoDB

- La tabla `agent-sessions` (clave `sessionID`) se define en el `template.yaml`.
- En cada invocación: se carga el historial del `session_id`, el agente responde y se guarda el historial actualizado (`travel_agent.messages`).
- A partir de aquí, el payload debe incluir `"user": {"session_id": "..."}`.

```bash
sam build && sam deploy
```

## 4. RAG con Bedrock Knowledge Base

1. Crear un bucket y subir el documento privado (`seattletouroperators.txt`):
   ```bash
   BUCKET_NAME="travel-agent-kb-$(date +%s)"
   aws s3 mb s3://$BUCKET_NAME
   aws s3 cp seattletouroperators.txt s3://$BUCKET_NAME/
   ```
2. En la consola de Bedrock (región `us-east-2`), crear la Knowledge Base `StrandsTravelAgentKB`:
   - Data source: S3 (el bucket anterior)
   - Embeddings: Titan Text Embeddings V2
   - Vector store: Quick create, Amazon S3 Vectors
3. Hacer **Sync** del data source y copiar el **Knowledge base ID**.
4. En `template.yaml`, agregar el parámetro `KnowledgeBaseId` y las variables de entorno:
   ```yaml
   KNOWLEDGE_BASE_ID: !Ref KnowledgeBaseId
   MIN_SCORE: "0.2"
   ```
   > `MIN_SCORE` se agregó porque la tool `retrieve` descarta los resultados con score menor a 0.4 por defecto. Los fragmentos del documento puntuaban entre 0.40 y 0.53, así que el agente no encontraba nada.
5. Agregar la tool `retrieve` al agente:
   ```python
   from strands_tools import http_request, retrieve
   tools=[flight_search, http_request, retrieve]
   ```
6. Desplegar:
   ```bash
   sam build
   sam deploy --parameter-overrides KnowledgeBaseId=<TU_KB_ID>
   ```

---

## Demo: una pregunta que usa las 3 tools

```bash
FUNCTION_NAME=$(aws cloudformation describe-stacks \
  --stack-name strands-travel-agent-stack \
  --query 'Stacks[0].Outputs[?OutputKey==`StrandsTravelAgentFunction`].OutputValue' \
  --output text)

aws lambda invoke \
  --function-name "$FUNCTION_NAME" \
  --payload '{"prompt": "I want to travel to Seattle. What flights are available, what will the weather be like this week, and which tour operators offer whale watching?", "user": {"session_id": "demo-1"}}' \
  response.json

cat response.json
```

### Orden esperado de ejecución (en teoría)

| # | Tool | Qué hace |
|---|---|---|
| 1 | `flight_search("Seattle")` | Devuelve las aerolíneas disponibles a Seattle |
| 2 | `http_request` → `api.weather.gov/points/47.6061,-122.3328` | Obtiene la cuadrícula del clima y la URL del pronóstico |
| 3 | `http_request` → URL del pronóstico | Obtiene el pronóstico de la semana |
| 4 | `retrieve("whale watching tour operators")` | Busca en la Knowledge Base y encuentra **Puget Sound Express** |
| 5 | (sin tool) | Nova junta todo y responde con vuelos, clima y operadores |

> El orden puede variar: el modelo decide en cada vuelta qué tool usar y puede pedir varias a la vez. Lo que no cambia es que el clima necesita **dos** llamadas HTTP seguidas, porque la segunda URL sale de la respuesta de la primera.

### Ver qué tools ejecutó realmente

```bash
aws logs tail "/aws/lambda/${FUNCTION_NAME##*:}" --since 5m
```

En los logs aparecen líneas como `Tool #1: flight_search`, `Tool #2: http_request`, … con el orden real.

---

## Limpieza

```bash
sam delete --stack-name strands-travel-agent-stack     # Lambda, DynamoDB, roles
aws s3 rb s3://<TU_BUCKET> --force                     # bucket del documento
```

En la consola:
- Bedrock → Knowledge bases → eliminar `StrandsTravelAgentKB`.
- S3 → Vector buckets → eliminar el vector bucket que creó la Knowledge Base.
- (Opcional) IAM → Roles → eliminar `AmazonBedrockExecutionRoleForKnowledgeBase_*`.
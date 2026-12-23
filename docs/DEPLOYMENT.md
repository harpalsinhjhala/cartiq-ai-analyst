# Deployment

## Docker Compose

```bash
cp .env.example .env      # add your LLM key
docker compose up --build
```

UI: http://localhost:8501 · API docs: http://localhost:8000/docs

One image runs both services. Only the API container receives the LLM key. CI builds the image and starts this stack on every push.

## Azure Container Apps

A guide, **not a tested deployment**. The API has no login, so its ingress stays internal; put the UI behind Microsoft Entra ID before sharing it.

```bash
RG=cartiq-rg; ENV=cartiq-env; ACR=<unique-registry-name>
az group create -n $RG -l centralindia
az acr create -g $RG -n $ACR --sku Basic
az acr build -r $ACR -t cartiq:1 .
az containerapp env create -g $RG -n $ENV -l centralindia

# API: internal only, key stored as a secret
az containerapp create -g $RG -n cartiq-api --environment $ENV \
  --image $ACR.azurecr.io/cartiq:1 --registry-server $ACR.azurecr.io --registry-identity system \
  --ingress internal --target-port 8000 --min-replicas 1 --max-replicas 1 \
  --cpu 1 --memory 2Gi \
  --secrets llm-key=<your-key> \
  --env-vars LLM_PROVIDER=groq LLM_MODEL=openai/gpt-oss-120b GROQ_API_KEY=secretref:llm-key

API=$(az containerapp show -g $RG -n cartiq-api --query properties.configuration.ingress.fqdn -o tsv)

# UI: public
az containerapp create -g $RG -n cartiq-ui --environment $ENV \
  --image $ACR.azurecr.io/cartiq:1 --registry-server $ACR.azurecr.io --registry-identity system \
  --ingress external --target-port 8501 --min-replicas 0 --max-replicas 1 \
  --env-vars CARTIQ_API_URL=https://$API STREAMLIT_SERVER_ADDRESS=0.0.0.0 STREAMLIT_SERVER_HEADLESS=true \
  --command streamlit --args run src/cartiq/ui/app.py
```

Keep one API replica: conversation memory lives in the process. Move memory and the request log to a shared store such as Azure Database for PostgreSQL before scaling out.

The pipeline runs separately, on Databricks ([databricks/](../databricks/)) or any Spark cluster.

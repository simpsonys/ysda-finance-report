gcloud functions deploy finance-radar-handler `
  --gen2 `
  --runtime=python310 `
  --region=asia-northeast3 `
  --entry-point=main_handler `
  --trigger-http `
  --allow-unauthenticated

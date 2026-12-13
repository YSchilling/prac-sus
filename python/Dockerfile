#   docker build -t powermodel-python:dev examples/python
FROM python:3.13-alpine
# hardware.json picks the coefficient file from POWERMODEL_CPU_MODEL / POWERMODEL_MACHINE_TYPE;
# POWERMODEL_COEF=/app/<file> overrides it.
COPY powermodel.py coef*.json hardware.json /app/
USER nobody
ENTRYPOINT ["python3", "/app/powermodel.py"]

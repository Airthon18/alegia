# Evaluación de la LSTM de LaLiga

La LSTM utiliza secuencias de los cinco partidos previos de cada equipo. Su salida se puede evaluar por separado y con una ponderación de 20 % en la mezcla de LaLiga. La mezcla habitual usa regresión de Poisson con corrección Dixon-Coles e HistGradientBoosting con Elo y forma de xG.

Desde `backend`, con el entorno de Python activo:

```powershell
python -m pip install -r requirements.txt
python -m pip install tensorflow-cpu
python model.py --lstm --evaluar
```

`--evaluar` guarda una comparación con Log Loss, Brier y calibración en `modelos_locales`, sin publicar un artefacto de inferencia. Para entrenar y evaluar el modelo habitual se usa `python model.py`. Una versión candidata solo reemplaza al modelo activo si su método supera al activo en Log Loss y Brier en el bloque de prueba temporal.

El servidor se inicia con `python -m uvicorn app:app --port 8001`. Carga el modelo activo cuando recibe la primera predicción de LaLiga. TensorFlow es opcional para servir la mezcla habitual y necesario para servir un modelo que integre la LSTM.

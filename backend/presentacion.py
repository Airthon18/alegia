"""Campos que pueden salir por las rutas de análisis deportivo."""
import re

_INTERNO = re.compile(
    r"\b(?:machine learning|aprendizaje automático|LSTM|Poisson|Dixon.Coles|Elo|"
    r"HistGradientBoosting|Log[ _-]?Loss|Brier|F1 Score|calibración|validación temporal|conjunto de datos|dataset|"
    r"entrenamiento (?:del modelo|de la IA)|versión del modelo|consumo de (?:la )?API|"
    r"FootyStats|API.Football|SerpApi|SUPABASE_SERVICE_KEY)\b", re.I,
)


def texto(valor):
    if not isinstance(valor, str):
        return None
    frases = re.split(r"(?<=[.!?])\s+|\n+", valor)
    return " ".join(frase for frase in frases if not _INTERNO.search(frase)) or None


def campos(datos, nombres):
    return {k: datos[k] for k in nombres.split() if k in datos}


def previa(datos):
    salida = campos(datos, "estado partido resultado_1x2 mas_2_5 ambos_marcan goles_esperados forma")
    if datos.get("estado") != "ok":
        salida["mensaje"] = "Aún no hay datos suficientes para pronosticar este partido."
    if (datos.get("historial") or {}).get("desactualizado"):
        salida["datos_atrasados"] = True
    if m := datos.get("mercados"):
        mercados = campos(m, "doble_oportunidad empate_no_apuesta goles_totales goles_equipo porteria_cero gana_por_2 ambos_marcan_y_mas_2_5 marcadores")
        if primer := m.get("primer_tiempo"):
            mercados["primer_tiempo"] = campos(primer, "resultado mas_0_5 mas_1_5 ambos_marcan goles_esperados")
        for nombre in ("corners", "tarjetas", "tiros", "tiros_puerta"):
            if bloque := m.get(nombre):
                mercados[nombre] = {"esperados": bloque["esperados"],
                                     "lineas": [campos(l, "linea mas menos") for l in bloque["lineas"]]}
        mercados["pendientes"] = [campos(p, "mercado nombre") for p in m.get("pendientes", [])]
        salida["mercados"] = mercados
    return salida


def vivo(datos):
    salida = campos(datos, "estado partido calculado_con estimado_unix resultado_90 mas_2_5 ambos_marcan marcadores_finales goles_restantes_esperados tiempo_extra")
    if datos.get("estado") != "ok":
        salida["mensaje"] = "Todavía faltan datos confirmados para actualizar el pronóstico."
    if anterior := datos.get("pronostico_previo"):
        salida["pronostico_previo"] = previa(anterior)
    return salida


def equipos(datos):
    salida = campos(datos, "equipo_local equipo_visitante prob_local prob_empate prob_visitante goles_esperados marcador_probable top_marcadores ambos_marcan over_2_5 estimacion_fiable")
    salida["recomendacion"] = texto(datos.get("recomendacion"))
    if (datos.get("historial_laliga") or {}).get("desactualizado"):
        salida["datos_atrasados"] = True
    if mercados := datos.get("mercados"):
        grupos = []
        for grupo in mercados.get("grupos", []):
            g = campos(grupo, "id titulo tipo esperado series items")
            if "series" in g:
                g["series"] = [{**campos(serie, "ambito etiqueta"),
                                 "lineas": [campos(linea, "linea over under cuota_over cuota_under")
                                             for linea in serie.get("lineas", [])]}
                                for serie in g["series"]]
            if "items" in g:
                g["items"] = [campos(item, "nombre prob cuota") for item in g["items"]]
            grupos.append(g)
        salida["mercados"] = {"grupos": grupos,
                              "destacados": [campos(d, "nombre prob cuota grupo grupo_titulo") for d in mercados.get("destacados", [])]}
    return salida


def debate(datos):
    claves = ("analisis_estadistico", "analisis_tactico", "analisis_betting", "punto_de_conflicto",
              "noticias_clave", "conclusion_comentarista", "apuesta_recomendada")
    salida = {k: seguro for k in claves if (seguro := texto(datos.get(k)))}
    salida.setdefault("conclusion_comentarista", "Por ahora no hay información suficiente para ampliar el análisis.")
    return salida

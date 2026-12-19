// Opciones de muestra. La disponibilidad de análisis la determina la sesión.
export const planes = [
  {
    id: "basico", nombre: "Básico", etiqueta: "Bienvenida", precio: "Gratis",
    cantidad: 3, periodo: "por única vez", beneficio: "consultas de bienvenida por cuenta",
    detalles: [], boton: "Crear cuenta gratis",
  },
  {
    id: "premium", nombre: "Premium", etiqueta: "Recomendado", precio: "S/ 19.90",
    cantidad: 30, periodo: "al mes", beneficio: "consultas mensuales",
    detalles: ["Todas las ligas disponibles", "Mercados avanzados"], boton: "Ver Premium",
  },
  {
    id: "paquete", nombre: "Comprar consultas", etiqueta: "Pago único", precio: "S/ 5.00",
    cantidad: 5, periodo: "por paquete", beneficio: "consultas adicionales",
    detalles: ["Sin suscripción"], boton: "Ver paquete",
  },
] as const;

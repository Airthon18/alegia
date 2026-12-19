import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/hooks/useAuth";
import { AuthModal } from "@/components/AuthModal";
import { AppLayout, type DestinoPublico } from "@/components/AppLayout";
import { SESION_VENCIDA } from "@/lib/api";
import { guardarRetorno, inicio, leerRetorno, vigente, type Abrir, type Accion, type Filtros, type Retorno, type Seleccion } from "@/lib/retorno";
import Home from "./Home";

const Proximos = lazy(() => import("@/components/Proximos").then(m => ({ default: m.Proximos })));
const Account = lazy(() => import("./Account"));
const Admin = lazy(() => import("./Admin"));
const News = lazy(() => import("./News"));
const Prediccion = lazy(() => import("./Prediccion"));

const rutas: Record<string, Accion["destino"]> = {
  "/prediccion": "prediccion", "/cuenta": "cuenta", "/historial": "historial", "/noticias": "noticias", "/admin": "admin",
};

export default function Index() {
  const { user, loading, isAdmin, signOut } = useAuth();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [pendiente, setPendiente] = useState(leerRetorno);
  const [filtros, setFiltros] = useState<Filtros>(pendiente?.agenda ?? inicio);
  const [seleccion, setSeleccion] = useState<Seleccion>();
  const [tab, setTab] = useState<Retorno["tab"]>("proximos");
  const [vencida, setVencida] = useState(false);
  const [posicion, setPosicion] = useState<number>();
  const foco = useRef<HTMLElement | null>(null);
  const entrando = useRef(false);
  const rutaCancelada = useRef<Accion["destino"]>();
  const anterior = useRef(user);
  const ruta = rutas[pathname];
  const [planes, setPlanes] = useState(false);

  const ejecutar = useCallback(({ destino, tab, partido }: Accion) => {
    if (destino === "partido") {
      if (partido?.proximos) navigate("/proximos");
      setSeleccion(partido);
      return;
    }
    if (destino === "inicio") return;
    setSeleccion(destino === "prediccion" ? partido : undefined);
    setTab(tab ?? "proximos");
    navigate("/" + destino);
    window.scrollTo(0, 0);
  }, [navigate]);

  const solicitar = useCallback((accion: Accion, modo: Retorno["modo"] = "registro") => {
    const agenda = accion.destino === "partido" ? { ...filtros, elegido: accion.partido.id } : filtros;
    const valor: Retorno = { ...accion, modo, agenda, scroll: window.scrollY, creado: Date.now() };
    foco.current = document.activeElement as HTMLElement | null;
    guardarRetorno(valor);
    setPendiente(valor);
  }, [filtros]);

  const abrir: Abrir = (accion, modo) => {
    if (user && !loading) ejecutar(accion);
    else solicitar(accion, modo);
  };

  function cancelar() {
    rutaCancelada.current = ruta;
    guardarRetorno(null);
    setPendiente(null);
    setVencida(false);
    if (ruta) navigate("/", { replace: true });
  }

  const volver = useCallback((sitio: DestinoPublico) => {
    setSeleccion(undefined);
    setPlanes(sitio === "planes");
    if (sitio === "hoy" || sitio === "vivo") setFiltros({ ...inicio, dia: sitio });
    navigate(sitio === "proximos" ? "/proximos" : "/");
    if (sitio !== "planes") window.scrollTo(0, 0);
  }, [navigate]);

  useEffect(() => {
    if (!planes || pathname !== "/") return;
    document.getElementById("planes")?.scrollIntoView();
  }, [pathname, planes]);

  useEffect(() => {
    if (loading) return;
    const teniaSesion = anterior.current;
    anterior.current = user;
    if (!user) entrando.current = false;
    if (!user && teniaSesion) {
      setSeleccion(undefined);
      navigate("/", { replace: true });
      return;
    }
    if (ruta !== rutaCancelada.current) rutaCancelada.current = undefined;
    if (!user && ruta && !pendiente && rutaCancelada.current !== ruta) solicitar({ destino: ruta });
    if (user && pendiente && !entrando.current) {
      guardarRetorno(null);
      setPendiente(null);
      setVencida(false);
      if (vigente(pendiente)) {
        setFiltros(pendiente.agenda);
        if (pendiente.destino === "inicio" || pendiente.destino === "partido") {
          if (ruta) navigate("/", { replace: true });
        }
        ejecutar(pendiente);
        setPosicion(pendiente.scroll);
      }
    }
  }, [loading, user, ruta, pendiente, solicitar, ejecutar, navigate]);

  useEffect(() => {
    // Tras un retorno OAuth, la lista puede llegar después de que se montó la página.
    if (posicion == null) return;
    const restaurar = () => {
      window.scrollTo(0, posicion);
      if (Math.abs(window.scrollY - posicion) < 2) setPosicion(undefined);
    };
    const observador = new ResizeObserver(restaurar);
    observador.observe(document.body);
    const limite = window.setTimeout(() => setPosicion(undefined), 8000);
    return () => {
      observador.disconnect();
      window.clearTimeout(limite);
    };
  }, [posicion]);

  useEffect(() => {
    const expirar = () => {
      if (entrando.current || !user) return;
      entrando.current = true;
      setVencida(true);
      solicitar({ destino: ruta ?? (seleccion ? "partido" : "inicio"), partido: seleccion, tab }, "login");
      void signOut();
    };
    window.addEventListener(SESION_VENCIDA, expirar);
    return () => window.removeEventListener(SESION_VENCIDA, expirar);
  }, [user, signOut, seleccion, solicitar, ruta, tab]);

  function salir() {
    cancelar();
    volver("hoy");
    void signOut();
  }

  const privada = !loading && user ? ruta : undefined;
  if (privada === "admin" && isAdmin) {
    return <Suspense fallback={<p className="shell" role="status">Cargando…</p>}>
      <Admin volver={() => volver("hoy")} salir={salir} />
    </Suspense>;
  }
  return <AppLayout activo={privada || (pathname === "/proximos" ? "proximos" : planes ? "planes" : filtros.dia === "vivo" ? "vivo" : "hoy")} abrir={abrir} navegar={volver} salir={salir}>
    <Suspense fallback={<p className="shell" role="status">Cargando…</p>}>
    {privada === "prediccion" ? <Prediccion key={user.id} tab={tab} setTab={setTab} seleccion={seleccion} seleccionar={setSeleccion} />
      : privada === "cuenta" || privada === "historial" ? <Account key={user.id} vista={privada} abrir={abrir} explorar={() => volver("hoy")} />
      : privada === "noticias" ? <News />
      : privada === "admin" ? <p className="shell py-10">El panel requiere un rol de administrador.</p>
      : pathname === "/proximos" ? <div className="shell prediction stack">
        <h1>Próximos partidos</h1>
        <Proximos seleccion={seleccion} seleccionar={setSeleccion} irEnVivo={() => volver("vivo")} solicitar={abrir} />
      </div>
      : <Home filtros={filtros} cambiar={f => { setPlanes(false); setFiltros(f); }} abrir={abrir} irProximos={() => volver("proximos")}
          seleccion={user ? seleccion : undefined} seleccionar={setSeleccion} explorar={() => volver("hoy")} />}
    </Suspense>
    {!loading && !user && pendiente && <AuthModal solicitud={pendiente} vencida={vencida} cancelar={cancelar} foco={foco.current} />}
  </AppLayout>;
}

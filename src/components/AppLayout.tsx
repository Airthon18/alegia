import { useState, type ReactNode } from "react";
import { CalendarDays, ChevronDown, CircleUserRound, Crown, History, Home, LogOut, Menu, Newspaper, Radio, Shield, Sparkles, Zap } from "lucide-react";
import { useAuth } from "@/hooks/useAuth";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import type { Abrir } from "@/lib/retorno";

export type DestinoPublico = "hoy" | "vivo" | "proximos" | "planes";

interface Props {
  children: ReactNode;
  abrir: Abrir;
  navegar: (sitio: DestinoPublico) => void;
  salir: () => void;
  activo: string;
}

export function AppLayout({ children, abrir, navegar, salir, activo }: Props) {
  const { user, profile, isAdmin, loading } = useAuth();
  const [menu, setMenu] = useState(false);
  const links = [
    { id: "hoy", label: "Inicio", Icon: Home, ir: () => navegar("hoy") },
    { id: "vivo", label: "Partidos en vivo", Icon: Radio, ir: () => navegar("vivo") },
    { id: "proximos", label: "Próximos partidos", Icon: CalendarDays, ir: () => navegar("proximos") },
    { id: "prediccion", label: "Predicciones IA", Icon: Sparkles, ir: () => abrir({ destino: "prediccion", tab: "chat" }) },
    { id: "historial", label: "Mi historial", Icon: History, ir: () => abrir({ destino: "historial" }) },
    { id: "planes", label: "Planes", Icon: Crown, ir: () => navegar("planes") },
    { id: "cuenta", label: "Mi cuenta", Icon: CircleUserRound, ir: () => abrir({ destino: "cuenta" }) },
  ];
  return <>
    <header className="cabecera">
      <div className="shell navbar">
        <button className="brand" aria-label="alegIA · Inicio" id="inicio" onClick={() => navegar("hoy")}>
          <span className="brand-icon"><Zap fill="currentColor" /></span>
          <span className="wordmark">aleg<span>IA</span></span>
        </button>
        <nav aria-label="Principal">
          {links.map(({ id, Icon, label, ir }) =>
            <button key={id} aria-current={activo === id ? "page" : undefined} onClick={ir}><Icon />{label}</button>)}
        </nav>
        <div className="nav-actions">
          {!loading && !user && <>
            <button className="btn quiet" onClick={() => abrir({ destino: "inicio" }, "login")}>Iniciar sesión</button>
            <button className="btn primary" onClick={() => abrir({ destino: "inicio" })}>Crear cuenta</button>
          </>}
          <DropdownMenu open={menu} onOpenChange={setMenu} modal={false}>
            <DropdownMenuTrigger aria-label={user ? "Menú de usuario" : "Menú"} className={"btn menu-trigger " + (user ? "secondary" : "compact-menu")}>
              {user ? <><CircleUserRound /><span>{profile?.full_name}</span><ChevronDown /></> : <Menu />}
            </DropdownMenuTrigger>
            <DropdownMenuContent className="nav-dropdown" align="end">
              {links.map(({ id, label, Icon, ir }) =>
                <DropdownMenuItem className="mobile-link" key={id} onSelect={() => { setMenu(false); ir(); }}><Icon />{label}</DropdownMenuItem>)}
              {user && <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => abrir({ destino: "noticias" })}><Newspaper />Noticias</DropdownMenuItem>
                {isAdmin && <DropdownMenuItem onSelect={() => abrir({ destino: "admin" })}><Shield />Administración</DropdownMenuItem>}
                <DropdownMenuItem onSelect={salir}><LogOut />Cerrar sesión</DropdownMenuItem>
              </>}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
    <main>{children}</main>
  </>;
}

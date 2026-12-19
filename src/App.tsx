import { lazy, Suspense } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AuthProvider } from "@/hooks/AuthProvider";
import Index from "./pages/Index";
import NotFound from "./pages/NotFound";

const Recovery = lazy(() => import("./pages/Recovery"));

const queryClient = new QueryClient({ defaultOptions: { queries: {
  retry: false, refetchOnWindowFocus: false, refetchOnReconnect: false,
} } });

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <AuthProvider>
          <Toaster />
          <Sonner />
          <BrowserRouter>
            <Routes>
              {["/", "/prediccion", "/cuenta", "/historial", "/proximos", "/noticias", "/admin"].map(path =>
                <Route key={path} path={path} element={<Index />} />
              )}
              <Route path="/recuperar" element={<Suspense fallback={<p role="status">Cargando…</p>}><Recovery /></Suspense>} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </TooltipProvider>
    </QueryClientProvider>
  );
}

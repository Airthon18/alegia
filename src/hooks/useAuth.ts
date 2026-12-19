import { createContext, useContext } from "react";

export interface User {
  id: string;
  email: string;
}

export interface Profile {
  full_name: string;
  created_at: string;
  avatar_url?: string;
}

interface AuthContextType {
  user: User | null;
  loading: boolean;
  errorSesion: string;
  isAdmin: boolean;
  recovery: boolean;
  requestRecovery: (email: string) => Promise<ResultadoAuth>;
  updatePassword: (password: string) => Promise<ResultadoAuth>;
  profile: Profile | null;
  signInWithGoogle: () => Promise<{ error: string | null }>;
  signIn: (email: string, password: string) => Promise<ResultadoAuth>;
  signUp: (email: string, password: string, fullName: string) => Promise<ResultadoAuth>;
  verifyCode: (email: string, code: string) => Promise<ResultadoAuth>; // código de 6 dígitos que llega al correo
  resendCode: (email: string) => Promise<ResultadoAuth>;
  signOut: () => Promise<void>;
}

export interface ResultadoAuth {
  error: string | null;
  needsVerification?: boolean; // hay que escribir el código que llegó al correo
  alreadyRegistered?: boolean; // ese correo ya tiene cuenta
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

import { create } from "zustand";

import { api, tokens } from "../lib/api";
import type { TokenPair, User } from "../lib/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => void;
  loadUser: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  loading: false,
  error: null,

  async login(email, password) {
    set({ loading: true, error: null });
    try {
      const pair = await api.post<TokenPair>("/auth/login", { email, password });
      tokens.set(pair.access_token, pair.refresh_token);
      const user = await api.get<User>("/auth/me");
      set({ user, loading: false });
    } catch (error) {
      set({ error: (error as Error).message, loading: false });
      throw error;
    }
  },

  async register(name, email, password) {
    set({ loading: true, error: null });
    try {
      const pair = await api.post<TokenPair>("/auth/register", {
        name,
        email,
        password,
        accepted_terms: true,
      });
      tokens.set(pair.access_token, pair.refresh_token);
      const user = await api.get<User>("/auth/me");
      set({ user, loading: false });
    } catch (error) {
      set({ error: (error as Error).message, loading: false });
      throw error;
    }
  },

  logout() {
    tokens.clear();
    set({ user: null });
  },

  async loadUser() {
    if (!tokens.access) return;
    set({ loading: true });
    try {
      const user = await api.get<User>("/auth/me");
      set({ user, loading: false });
    } catch {
      set({ user: null, loading: false });
    }
  },
}));

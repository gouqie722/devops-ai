import { create } from 'zustand';
import type { User } from '../types/api';

// 只保存当前用户信息，不保存任何令牌，也不持久化到 localStorage。
// unknown：尚未调用 /auth/me；anonymous：确认未登录或会话失效。
export type AuthStatus = 'unknown' | 'authenticated' | 'anonymous';

interface AuthState {
  user: User | null;
  status: AuthStatus;
  setUser: (user: User) => void;
  clearUser: () => void;
}

export const useAuthStore = create<AuthState>()((set) => ({
  user: null,
  status: 'unknown',
  setUser: (user) => set({ user, status: 'authenticated' }),
  clearUser: () => set({ user: null, status: 'anonymous' }),
}));

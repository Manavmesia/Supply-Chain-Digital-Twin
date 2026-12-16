import React, { useEffect, useState } from 'react';
import { authApi } from '../services/api';
import { AuthContext, type AuthUser } from './useAuth';

function readInitialAuthUser(): AuthUser | null {
  try {
    const token = localStorage.getItem('access_token');
    const savedUser = localStorage.getItem('user_info');
    if (token && savedUser) {
      return JSON.parse(savedUser) as AuthUser;
    }
    if (token) {
      const parts = token.split('.');
      if (parts.length === 3) {
        const payload = JSON.parse(atob(parts[1])) as { sub?: string; role?: string };
        const parsedUser: AuthUser = {
          username: payload.sub || 'user',
          role: payload.role || 'operator',
        };
        localStorage.setItem('user_info', JSON.stringify(parsedUser));
        return parsedUser;
      }
    }
  } catch (e) {
    console.warn('Failed to restore auth session:', e);
    localStorage.removeItem('access_token');
    localStorage.removeItem('user_info');
  }
  return null;
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(() => readInitialAuthUser());
  const loading = false;

  useEffect(() => {
    const handleUnauthorized = () => setUser(null);
    window.addEventListener('auth:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('auth:unauthorized', handleUnauthorized);
  }, []);

  const login = async (username: string, password: string): Promise<boolean> => {
    try {
      const data = await authApi.login(username, password);
      if (data && data.access_token) {
        let role = 'operator';
        try {
          const parts = data.access_token.split('.');
          if (parts.length === 3) {
            const payload = JSON.parse(atob(parts[1])) as { role?: string };
            if (payload.role) role = payload.role;
          }
        } catch {
          // fallback role
        }
        const authUser: AuthUser = { username, role };
        setUser(authUser);
        localStorage.setItem('user_info', JSON.stringify(authUser));
        return true;
      }
      return false;
    } catch (err) {
      console.error('Login failed:', err);
      return false;
    }
  };

  const logout = () => {
    authApi.logout();
    localStorage.removeItem('user_info');
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isAuthenticated: !!user,
        loading,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

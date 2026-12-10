/**
 * Research AI Quest — Authentication Provider (Supabase + Google OAuth / PKCE)
 */

import React, { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import type { Session, User } from '@supabase/supabase-js';
import { supabase, supabaseConfigured } from '../lib/supabase';

interface AuthContextType {
  user: User | null;
  session: Session | null;
  loading: boolean;
  authError: string | null;
  clearAuthError: () => void;
  signIn: (email: string, pass: string) => Promise<{ error: Error | null }>;
  signUp: (email: string, pass: string) => Promise<{ error: Error | null; needsEmailConfirmation?: boolean }>;
  signInWithGoogle: () => Promise<{ error: Error | null }>;
  signOut: () => Promise<void>;
  resetPassword: (email: string) => Promise<{ error: Error | null }>;
  updatePassword: (password: string) => Promise<{ error: Error | null }>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

function persistSessionStorage(currentSession: Session | null): void {
  if (typeof window === 'undefined') return;
  try {
    if (currentSession) {
      localStorage.setItem('quest_active_session', JSON.stringify(currentSession));
      if (currentSession.access_token) {
        localStorage.setItem('quest_access_token', currentSession.access_token);
      }
    } else {
      localStorage.removeItem('quest_active_session');
      localStorage.removeItem('quest_access_token');
    }
  } catch (_) {}
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);

  const clearAuthError = useCallback(() => setAuthError(null), []);

  useEffect(() => {
    if (!supabaseConfigured) {
      setLoading(false);
      return;
    }

    let cancelled = false;

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, currentSession) => {
      if (cancelled) return;
      if (event === 'PASSWORD_RECOVERY' && typeof window !== 'undefined') {
        window.location.hash = '#/auth/reset-password';
      }
      setSession(currentSession);
      setUser(currentSession?.user || null);
      persistSessionStorage(currentSession);
      setLoading(false);
    });

    async function initAuth() {
      try {
        if (typeof window !== 'undefined') {
          const searchParams = new URLSearchParams(window.location.search);
          const rawHash = window.location.hash || '';
          const hashQueryStr = rawHash.replace(/^#\/?/, '');
          const hashParams = new URLSearchParams(hashQueryStr);

          const urlErr =
            searchParams.get('error_description') ||
            searchParams.get('error') ||
            hashParams.get('error_description') ||
            hashParams.get('error');

          if (urlErr) {
            if (!cancelled) setAuthError(urlErr);
            window.history.replaceState({}, '', `${window.location.pathname}#/auth/login`);
          } else {
            const pkceCode = searchParams.get('code');
            const flowType = searchParams.get('type') || hashParams.get('type');

            if (pkceCode) {
              const { data, error } = await supabase.auth.exchangeCodeForSession(pkceCode);
              const nextHash = flowType === 'recovery' ? '#/auth/reset-password' : '#/app/new';
              window.history.replaceState({}, '', `${window.location.pathname}${nextHash}`);
              if (!cancelled) {
                if (error) {
                  setAuthError(error.message);
                } else if (data?.session) {
                  setSession(data.session);
                  setUser(data.session.user);
                  persistSessionStorage(data.session);
                }
              }
            } else if (rawHash.includes('access_token=')) {
              const at = hashParams.get('access_token');
              const rt = hashParams.get('refresh_token');
              if (at) {
                const { data, error } = await supabase.auth.setSession({
                  access_token: at,
                  refresh_token: rt || '',
                });
                const nextHash = flowType === 'recovery' ? '#/auth/reset-password' : '#/app/new';
                window.location.hash = nextHash;
                if (!cancelled) {
                  if (error) {
                    setAuthError(error.message);
                  } else if (data?.session) {
                    setSession(data.session);
                    setUser(data.session.user);
                    persistSessionStorage(data.session);
                  }
                }
              }
            }
          }
        }

        const { data } = await supabase.auth.getSession();
        if (!cancelled) {
          setSession(data.session);
          setUser(data.session?.user || null);
          persistSessionStorage(data.session);
        }
      } catch (err) {
        if (!cancelled && err instanceof Error) {
          setAuthError(err.message);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    initAuth();

    return () => {
      cancelled = true;
      subscription.unsubscribe();
    };
  }, []);

  const signIn = async (email: string, pass: string) => {
    setAuthError(null);
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password: pass,
    });
    if (!error && data.session) {
      setSession(data.session);
      setUser(data.session.user);
      persistSessionStorage(data.session);
    }
    return { error: error ? new Error(error.message) : null };
  };

  const signUp = async (email: string, pass: string) => {
    setAuthError(null);
    const redirectUrl =
      typeof window !== 'undefined'
        ? `${window.location.origin}/dashboard.html`
        : 'http://127.0.0.1:8123/dashboard.html';
    const { data, error } = await supabase.auth.signUp({
      email,
      password: pass,
      options: {
        emailRedirectTo: redirectUrl,
      },
    });
    if (!error && data.session) {
      setSession(data.session);
      setUser(data.session.user);
      persistSessionStorage(data.session);
    }
    return {
      error: error ? new Error(error.message) : null,
      needsEmailConfirmation: Boolean(!error && data.user && !data.session),
    };
  };

  const signInWithGoogle = async () => {
    setAuthError(null);
    const redirectUrl =
      typeof window !== 'undefined'
        ? `${window.location.origin}/dashboard.html`
        : 'http://127.0.0.1:8123/dashboard.html';

    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: redirectUrl,
        queryParams: {
          access_type: 'offline',
          prompt: 'consent',
        },
      },
    });
    return { error: error ? new Error(error.message) : null };
  };

  const signOut = async () => {
    setAuthError(null);
    try {
      await supabase.auth.signOut();
    } catch (_) {}
    setSession(null);
    setUser(null);
    persistSessionStorage(null);
    try {
      for (let i = localStorage.length - 1; i >= 0; i--) {
        const key = localStorage.key(i);
        if (key && (key.startsWith('sb-') || key.includes('supabase.auth.token'))) {
          localStorage.removeItem(key);
        }
      }
    } catch (_) {}
  };

  const resetPassword = async (email: string) => {
    setAuthError(null);
    const redirectTo =
      typeof window !== 'undefined'
        ? `${window.location.origin}/dashboard.html?type=recovery`
        : 'http://127.0.0.1:8123/dashboard.html?type=recovery';
    const { error } = await supabase.auth.resetPasswordForEmail(email, { redirectTo });
    return { error: error ? new Error(error.message) : null };
  };

  const updatePassword = async (password: string) => {
    setAuthError(null);
    const { error } = await supabase.auth.updateUser({ password });
    return { error: error ? new Error(error.message) : null };
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        session,
        loading,
        authError,
        clearAuthError,
        signIn,
        signUp,
        signInWithGoogle,
        signOut,
        resetPassword,
        updatePassword,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

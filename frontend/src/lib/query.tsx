import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

export type QueryKey = readonly unknown[];

interface CacheEntry {
  data: unknown;
  updatedAt: number;
}

type NotifyKind = 'data' | 'invalidate';
type Listener = (kind: NotifyKind, keyPrefix?: QueryKey) => void;

function keyStartsWith(key: QueryKey, prefix: QueryKey): boolean {
  if (prefix.length > key.length) return false;
  return prefix.every((part, idx) => Object.is(key[idx], part));
}

function serializeKey(key: QueryKey): string {
  return JSON.stringify(key);
}

export interface QueryClientOptions {
  defaultOptions?: {
    queries?: {
      staleTime?: number;
      refetchOnWindowFocus?: boolean;
      retry?: number | boolean;
    };
  };
}

export class QueryClient {
  private cache = new Map<string, CacheEntry>();
  private keys = new Map<string, QueryKey>();
  private inflight = new Map<string, Promise<unknown>>();
  private listeners = new Set<Listener>();
  public readonly staleTime: number;

  constructor(opts?: QueryClientOptions) {
    this.staleTime = opts?.defaultOptions?.queries?.staleTime ?? 0;
  }

  getQueryData<T = unknown>(key: QueryKey): T | undefined {
    const entry = this.cache.get(serializeKey(key));
    return entry?.data as T | undefined;
  }

  setQueryData<T = unknown>(key: QueryKey, data: T): void {
    const id = serializeKey(key);
    this.keys.set(id, key);
    this.cache.set(id, { data, updatedAt: Date.now() });
    // Notify subscribers with 'data' so they update state WITHOUT refetching (fixes infinite loop).
    this.notify('data', key);
  }

  fetchQuery<T = unknown>(key: QueryKey, fn: () => Promise<T>): Promise<T> {
    const id = serializeKey(key);
    const existing = this.inflight.get(id);
    if (existing) return existing as Promise<T>;
    const promise = fn()
      .then((result) => {
        this.setQueryData(key, result);
        return result;
      })
      .finally(() => {
        this.inflight.delete(id);
      });
    this.inflight.set(id, promise);
    return promise;
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private notify(kind: NotifyKind, prefix?: QueryKey): void {
    this.listeners.forEach((fn) => fn(kind, prefix));
  }

  async invalidateQueries(opts?: { queryKey?: QueryKey }): Promise<void> {
    const prefix = opts?.queryKey;
    if (!prefix) {
      this.cache.forEach((entry) => {
        entry.updatedAt = 0;
      });
      this.notify('invalidate', undefined);
      return;
    }
    this.keys.forEach((k, id) => {
      if (keyStartsWith(k, prefix)) {
        const entry = this.cache.get(id);
        if (entry) entry.updatedAt = 0;
      }
    });
    this.notify('invalidate', prefix);
  }
}

const QueryClientContext = createContext<QueryClient | null>(null);

export function QueryClientProvider({ client, children }: { client: QueryClient; children: ReactNode }) {
  return <QueryClientContext.Provider value={client}>{children}</QueryClientContext.Provider>;
}

export function useQueryClient(): QueryClient {
  const ctx = useContext(QueryClientContext);
  if (!ctx) throw new Error('QueryClientProvider is missing');
  return ctx;
}

export interface UseQueryOptions<TData> {
  queryKey: QueryKey;
  queryFn: () => Promise<TData>;
  enabled?: boolean;
  refetchInterval?: number | false;
  staleTime?: number;
  retry?: number | boolean;
}

export interface UseQueryResult<TData> {
  data: TData | undefined;
  error: Error | null;
  isLoading: boolean;
  isFetching: boolean;
  isError: boolean;
  refetch: () => Promise<void>;
}

export function useQuery<TData>(options: UseQueryOptions<TData>): UseQueryResult<TData> {
  const client = useQueryClient();
  const keyStr = serializeKey(options.queryKey);
  const keyRef = useRef<QueryKey>(options.queryKey);
  keyRef.current = options.queryKey;
  const fnRef = useRef(options.queryFn);
  fnRef.current = options.queryFn;
  const enabled = options.enabled ?? true;
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const [data, setData] = useState<TData | undefined>(() => client.getQueryData<TData>(options.queryKey));
  const [error, setError] = useState<Error | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(enabled && client.getQueryData(options.queryKey) === undefined);
  const [isFetching, setIsFetching] = useState<boolean>(false);

  const runFetch = useCallback(async () => {
    if (!enabled) return;
    setIsFetching(true);
    try {
      const result = await client.fetchQuery<TData>(keyRef.current, () => fnRef.current());
      if (!mountedRef.current) return;
      setData(result);
      setError(null);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(err instanceof Error ? err : new Error(String(err)));
    } finally {
      if (mountedRef.current) { setIsLoading(false); setIsFetching(false); }
    }
  }, [client, enabled]);

  useEffect(() => {
    const cached = client.getQueryData<TData>(keyRef.current);
    setData(cached);
    if (!enabled) {
      setIsLoading(false);
      return;
    }
    if (cached === undefined) setIsLoading(true);
    void runFetch();
  }, [client, enabled, keyStr, runFetch]);

  useEffect(() => {
    return client.subscribe((kind, prefix) => {
      if (!enabled) return;
      if (!prefix || keyStartsWith(keyRef.current, prefix)) {
        if (kind === 'data') {
          if (serializeKey(keyRef.current) === (prefix ? serializeKey(prefix) : '')) {
            const cached = client.getQueryData<TData>(keyRef.current);
            if (cached !== undefined) {
              setData(cached);
              setIsLoading(false);
            }
          }
          return;
        }
        void runFetch();
      }
    });
  }, [client, enabled, keyStr, runFetch]);

  useEffect(() => {
    if (!enabled || !options.refetchInterval) return;
    const timer = window.setInterval(() => {
      void runFetch();
    }, options.refetchInterval);
    return () => window.clearInterval(timer);
  }, [enabled, options.refetchInterval, runFetch]);

  return { data, error, isLoading, isFetching, isError: error !== null, refetch: runFetch };
}

export interface UseMutationOptions<TData, TVariables> {
  mutationFn: (variables: TVariables) => Promise<TData>;
  onSuccess?: (data: TData, variables: TVariables) => void | Promise<void>;
  onError?: (error: Error, variables: TVariables) => void;
}

export interface UseMutationResult<TData, TVariables> {
  data: TData | undefined;
  error: Error | null;
  isPending: boolean;
  isError: boolean;
  isSuccess: boolean;
  mutate: (variables: TVariables) => void;
  mutateAsync: (variables: TVariables) => Promise<TData>;
  reset: () => void;
}

export function useMutation<TData = unknown, TVariables = void>(
  options: UseMutationOptions<TData, TVariables>,
): UseMutationResult<TData, TVariables> {
  const [data, setData] = useState<TData | undefined>(undefined);
  const [error, setError] = useState<Error | null>(null);
  const [isPending, setIsPending] = useState(false);
  const [isSuccess, setIsSuccess] = useState(false);

  const mutateAsync = useCallback(
    async (variables: TVariables): Promise<TData> => {
      setIsPending(true);
      setError(null);
      setIsSuccess(false);
      try {
        const res = await options.mutationFn(variables);
        setData(res);
        setIsSuccess(true);
        if (options.onSuccess) await options.onSuccess(res, variables);
        return res;
      } catch (err) {
        const e = err instanceof Error ? err : new Error(String(err));
        setError(e);
        if (options.onError) options.onError(e, variables);
        throw e;
      } finally {
        setIsPending(false);
      }
    },
    [options],
  );

  const mutate = useCallback(
    (variables: TVariables) => {
      void mutateAsync(variables).catch(() => undefined);
    },
    [mutateAsync],
  );

  const reset = useCallback(() => {
    setData(undefined);
    setError(null);
    setIsPending(false);
    setIsSuccess(false);
  }, []);

  return { data, error, isPending, isError: error !== null, isSuccess, mutate, mutateAsync, reset };
}

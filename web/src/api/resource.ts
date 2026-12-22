// Reading a resource of the API in a component: the answers of the last requests are
// kept, so that switching back and forth (holes, the truth switch) does not ask again.

import { useEffect, useState } from "react";

import { apiUrl, get, type Params } from "./client";
import { reportError } from "../state/errors";

const KEPT = 40;
const cache = new Map<string, Promise<unknown>>();

export function fetchCached<T>(path: string, params?: Params): Promise<T> {
  const key = apiUrl(path, params);
  const found = cache.get(key);
  if (found) {
    cache.delete(key); // move to the end: most recently used
    cache.set(key, found);
    return found as Promise<T>;
  }
  const request = get<T>(path, params);
  cache.set(key, request);
  request.catch(() => cache.delete(key));
  while (cache.size > KEPT) cache.delete(cache.keys().next().value!);
  return request;
}

export function forgetCached(prefix: string): void {
  for (const key of [...cache.keys()]) {
    if (key.startsWith(`/api${prefix}`)) cache.delete(key);
  }
}

export interface Resource<T> {
  data: T | null;
  loading: boolean;
  failed: boolean;
}

/** The answer of `GET path?params`, or nothing while `path` is null. */
export function useResource<T>(path: string | null, params?: Params): Resource<T> {
  const key = path === null ? null : apiUrl(path, params);
  const [state, setState] = useState<{ key: string | null; data: T | null; failed: boolean }>({
    key: null,
    data: null,
    failed: false,
  });
  useEffect(() => {
    if (key === null || path === null) return;
    let live = true;
    fetchCached<T>(path, params)
      .then((data) => {
        if (live) setState({ key, data, failed: false });
      })
      .catch((error) => {
        if (!live) return;
        setState({ key, data: null, failed: true });
        reportError(error);
      });
    return () => {
      live = false;
    };
  }, [key]);
  if (key === null) return { data: null, loading: false, failed: false };
  if (state.key !== key) return { data: null, loading: true, failed: false };
  return { data: state.data, loading: false, failed: state.failed };
}

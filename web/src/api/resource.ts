// Reading a resource of the API in a component: the answers of the last requests are
// kept, so that switching back and forth (holes, the truth switch) does not ask again.

import { useEffect, useState } from "react";

import { apiUrl, get, getBytes, type Params } from "./client";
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
  for (const kept of [cache, bytesCache]) {
    for (const key of [...kept.keys()]) {
      if (key.startsWith(`/api${prefix}`)) kept.delete(key);
    }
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

const BYTES_KEPT = 8;
const bytesCache = new Map<string, Promise<ArrayBuffer>>();

/** The bytes of `GET path?params` (a field of a rock grid), or nothing while `path` is null. */
export function useBytes(path: string | null, params?: Params): Resource<ArrayBuffer> {
  const key = path === null ? null : apiUrl(path, params);
  const [state, setState] = useState<{ key: string | null; data: ArrayBuffer | null; failed: boolean }>(
    { key: null, data: null, failed: false },
  );
  useEffect(() => {
    if (key === null || path === null) return;
    let live = true;
    let request = bytesCache.get(key);
    if (!request) {
      request = getBytes(path, params);
      bytesCache.set(key, request);
      request.catch(() => bytesCache.delete(key));
      while (bytesCache.size > BYTES_KEPT) bytesCache.delete(bytesCache.keys().next().value!);
    }
    request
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

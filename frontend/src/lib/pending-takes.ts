import { queryOptions } from "@tanstack/react-query"

/**
 * Takes recorded and not saved yet, kept in this browser (IndexedDB: a recording is
 * too big for localStorage). A reload, a crash or a closed tab doesn't cost the
 * candidate a take: the recording is still here, and its upload goes on.
 */

export type PendingTake = {
  /** One take: an upload in progress belongs to it, and to no other. */
  id: string
  token: string
  questionId: number
  blob: Blob
  format: "audio" | "video"
  seconds: number
  recordedAt: number
}

const DATABASE = "terna"
const STORE = "pending-takes"
// The link lasts a week; a take older than that can't be sent anyway.
const KEEP_MS = 8 * 24 * 60 * 60 * 1000

const keyOf = (token: string, questionId: number) => `${token}:${questionId}`

let opening: Promise<IDBDatabase> | null = null

function database(): Promise<IDBDatabase> {
  opening ??= new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 1)
    request.onupgradeneeded = () => {
      request.result
        .createObjectStore(STORE)
        .createIndex("token", "token", { unique: false })
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error("indexedDB"))
  }).catch((error: unknown) => {
    opening = null
    throw error
  })
  return opening
}

function run<T>(
  mode: IDBTransactionMode,
  action: (store: IDBObjectStore) => IDBRequest<T>
): Promise<T> {
  return database().then(
    (db) =>
      new Promise<T>((resolve, reject) => {
        const transaction = db.transaction(STORE, mode)
        const request = action(transaction.objectStore(STORE))
        transaction.oncomplete = () => resolve(request.result)
        transaction.onerror = () =>
          reject(transaction.error ?? new Error("indexedDB"))
        transaction.onabort = () =>
          reject(transaction.error ?? new Error("indexedDB"))
      })
  )
}

/** The link's takes waiting to be saved, by question. None if the browser can't keep them. */
export async function pendingTakes(
  token: string
): Promise<Map<number, PendingTake>> {
  try {
    const takes = await run<PendingTake[]>("readonly", (store) =>
      store.index("token").getAll(token)
    )
    const fresh = takes.filter((take) => Date.now() - take.recordedAt < KEEP_MS)
    return new Map(fresh.map((take) => [take.questionId, take]))
  } catch {
    return new Map()
  }
}

/** Keep a take until it's saved. False when this browser can't (private mode, full disk). */
export async function keepPendingTake(take: PendingTake): Promise<boolean> {
  try {
    await run("readwrite", (store) =>
      store.put(take, keyOf(take.token, take.questionId))
    )
    return true
  } catch {
    return false
  }
}

export async function dropPendingTake(
  token: string,
  questionId: number
): Promise<void> {
  try {
    await run("readwrite", (store) => store.delete(keyOf(token, questionId)))
  } catch {
    // Nothing kept, nothing to drop.
  }
}

/** Once the answers are sent, nothing of them stays in the browser. */
export async function dropPendingTakes(token: string): Promise<void> {
  try {
    await run("readwrite", (store) =>
      // Every key that starts with the token: "token:" up to "token;" (":" + 1).
      store.delete(IDBKeyRange.bound(`${token}:`, `${token};`, false, true))
    )
  } catch {
    // Nothing kept, nothing to drop.
  }
}

/** The link's pending takes, read once per visit and kept in step by the page. */
export const pendingTakesQuery = (token: string) =>
  queryOptions({
    queryKey: ["pending-takes", token],
    queryFn: () => pendingTakes(token),
    staleTime: Infinity,
    gcTime: Infinity,
  })

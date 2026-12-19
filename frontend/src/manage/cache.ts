/**
 * Кэш списков на клиенте (BL-63): при переключении разделов сразу показываются прошлые данные, свежие приходят
 * в фоне и заменяют их. Хранится в памяти вкладки, отдельно для каждого клиента API (в тестах — свой у каждого).
 */
const stores = new WeakMap<object, Map<string, unknown>>();

function store(owner: object): Map<string, unknown> {
  let map = stores.get(owner);
  if (!map) {
    map = new Map();
    stores.set(owner, map);
  }
  return map;
}

export function cached<T>(owner: object, key: string): T | null {
  return (store(owner).get(key) as T | undefined) ?? null;
}

export function remember<T>(owner: object, key: string, data: T): T {
  store(owner).set(key, data);
  return data;
}

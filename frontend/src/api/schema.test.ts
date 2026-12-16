// @vitest-environment node
/**
 * Типы фронтенда не расходятся с контрактом: schema.d.ts совпадает с тем, что генерируется из
 * docs/api/live-v1.openapi.yaml. Обновить: `npm run gen:api`.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import openapiTS, { astToString } from "openapi-typescript";
import { describe, expect, it } from "vitest";

const SCHEMA = resolve(process.cwd(), "../docs/api/live-v1.openapi.yaml");
const TYPES = resolve(process.cwd(), "src/api/schema.d.ts");

describe("OpenAPI-типы", () => {
  it("schema.d.ts сгенерирован из текущей схемы", async () => {
    const generated = astToString(await openapiTS(readFileSync(SCHEMA, "utf-8")));
    const committed = readFileSync(TYPES, "utf-8");
    const body = (text: string) => text.replace(/^\/\*\*[\s\S]*?\*\/\s*/, "").trim();
    expect(body(committed), "npm run gen:api").toBe(body(generated));
  });
});

describe("OpenAPI-типы Кабинета", () => {
  it("cabinet-schema.d.ts сгенерирован из docs/api/cabinet-v1.openapi.yaml", async () => {
    const schema = resolve(process.cwd(), "../docs/api/cabinet-v1.openapi.yaml");
    const types = resolve(process.cwd(), "src/api/cabinet-schema.d.ts");
    const generated = astToString(await openapiTS(readFileSync(schema, "utf-8")));
    const body = (text: string) => text.replace(/^\/\*\*[\s\S]*?\*\/\s*/, "").trim();
    expect(body(readFileSync(types, "utf-8")), "npm run gen:api:cabinet").toBe(body(generated));
  });
});

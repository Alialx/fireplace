"use strict";
// Makes JavaScript and TypeScript code see API responses in the new format. `instrument.py` sends
// the code's own requests through `call`, so it does not matter how a test fakes the response.
// The rules for changing data are those of contract_shim.py, and a test compares the two.

const fs = require("node:fs");
const path = require("node:path");

const SAMPLES = { string: "sample", integer: 1, number: 1.0, boolean: true, array: [] };
const VERB = /^\$?(get|post|put|patch|delete|head|options)$/i;

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const has = (object, name) => Object.prototype.hasOwnProperty.call(object, name);
const properties = (schema) => schema.properties || {};

function sample(schema) {
  if (schema.type === "object" || Object.keys(properties(schema)).length) {
    const names = schema.required || [];
    return Object.fromEntries(names.map((name) => [name, sample(properties(schema)[name] || {})]));
  }
  return SAMPLES[schema.type] ?? null;
}

function carry(value, kind, schema) {
  if (schema.type === kind) return value;
  const result = sample(schema);
  if (isObject(result)) {
    const fits = Object.keys(result).filter((name) => properties(schema)[name]?.type === kind);
    if (fits.length === 1) result[fits[0]] = value;
  }
  return result;
}

function convert(value, before, after) {
  const [from, to] = [before.type, after.type];
  if (value === null || value === undefined || !from || !to || from === to) return value;
  if (to === "string") return typeof value === "string" ? value : JSON.stringify(value);
  if ((to === "integer" || to === "number") && typeof value !== "object") {
    const number = Number(value);
    if (Number.isNaN(number) || value === "") return SAMPLES[to];
    return to === "integer" ? Math.trunc(number) : number;
  }
  return to === "object" ? carry(value, from, after) : value;
}

function conform(value, before, after) {
  if (Array.isArray(value)) {
    return value.map((item) => conform(item, before.items || {}, after.items || {}));
  }
  if (!isObject(value)) return convert(value, before, after);
  if (!Object.keys(properties(after)).length) return value;
  const [old, now] = [properties(before), properties(after)];
  const removed = Object.keys(value).filter((name) => has(old, name) && !has(now, name));
  const added = (after.required || []).filter((name) => !has(old, name) && !has(value, name));
  const result = {};
  for (const [name, item] of Object.entries(value)) {
    if (!removed.includes(name)) result[name] = conform(item, old[name] || {}, now[name] || {});
  }
  for (const name of added) {
    // One field out and one in looks like a rename or a move, so keep the value.
    result[name] =
      removed.length === 1 && added.length === 1
        ? carry(value[removed[0]], old[removed[0]].type, now[name])
        : sample(now[name]);
  }
  return result;
}

let rules;
function findRule(name, values) {
  rules ??= JSON.parse(fs.readFileSync(path.join(__dirname, "contract.json"), "utf8"));
  let method = VERB.test(name) ? name.replace("$", "").toUpperCase() : undefined;
  let url;
  for (const value of values.slice(0, 3)) {
    if (typeof value === "string" && VERB.test(value)) method = value.toUpperCase();
    else if (typeof value === "string" || value instanceof URL) url ??= String(value);
    else if (isObject(value)) {
      if (typeof value.url === "string") url ??= value.url; // a Request, or a client's settings
      if (typeof value.method === "string") method = value.method.toUpperCase();
    }
  }
  if (url === undefined) return undefined;
  const place = `/${url.replace(/^\w+:\/\/[^/]+/, "").split(/[?#]/)[0].replace(/^\/+/, "")}`;
  return rules.find(
    (rule) => rule.method === (method || "GET") && new RegExp(rule.pattern).test(place),
  );
}

/** Whether data has everything the old format promises, so it is safe to say it is a response. */
function looksOld(value, schema) {
  if (Array.isArray(value)) return value.length > 0 && looksOld(value[0], schema.items || {});
  const names = schema.required?.length ? schema.required : Object.keys(properties(schema));
  return isObject(value) && names.length > 0 && names.every((name) => has(value, name));
}

function adapt(result, rule, own) {
  if (result === null || typeof result !== "object") return result;
  const change = (data) => conform(data, rule.old, rule.new);
  const failed = result.ok === false || result.status >= 400;
  if (typeof result.json === "function") {
    if (failed) return result;
    // A test may return the same object many times, so it is wrapped and not changed.
    return new Proxy(result, {
      get(target, key) {
        const value = target[key];
        if (key === "json") return async (...values) => change(await value.apply(target, values));
        if (key === "text" && value) {
          return async () => {
            const text = await value.call(target);
            try {
              return JSON.stringify(change(JSON.parse(text)));
            } catch {
              return text;
            }
          };
        }
        if (key === "clone" && value) return () => adapt(value.call(target), rule, own);
        if (key === "then" && value) {
          return (done, ...rest) =>
            value.call(target, done && ((item) => done(adapt(item, rule, own))), ...rest);
        }
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
  }
  if (typeof result.then === "function") return result.then((item) => adapt(item, rule, own));
  if (failed) return result;
  if (has(result, "data") && !has(properties(rule.old), "data")) {
    return { ...result, data: change(result.data) }; // axios
  }
  // Data without its response, such as from a client that unwraps it. The project's own functions
  // may return anything, and the requests inside them are already covered.
  return !own && looksOld(result, rule.old) ? change(result) : result;
}

function call(target, name, values, label, own) {
  const result = name === null ? target(...values) : target[name](...values);
  const rule = findRule(label, values);
  return rule ? adapt(result, rule, own) : result;
}

module.exports = { call, conform };

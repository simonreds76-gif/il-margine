"use strict";

const fs = require("node:fs");
const path = require("node:path");
const {randomUUID} = require("node:crypto");
const {gzipSync,gunzipSync} = require("node:zlib");

const KIND = "theo-full-ladder";
const MARKETS = ["shots", "onTargetScoringAttempt", "goalkeeperSaves"];
const HORIZONS = ["short", "medium", "long", "extraLong"];
const origin = "https://www.statshub.com";
const minute = 60000;
const stop = new Set(["SIGN_IN", "ACCESS_DENIED", "RATE_LIMIT"]);
const retryable = new Set(["READ_FAILED","INCOMPLETE_PAGE","MIXED_FIXTURE","MIXED_MARKET","ROW_SCHEMA"]);

function windowFor(fixture) {
    if (!/^\d{1,20}$/.test(fixture.id) || !Number.isSafeInteger(fixture.start) || fixture.start < 1e9)
        throw new Error("FIXTURE_SCHEMA");
    return [fixture.start * 1000 - 60 * minute, fixture.start * 1000 - 40 * minute];
}

function requestPath(id, marketType) {
    return "/api/value-bets-v4?" + new URLSearchParams({
        group:"3", showAll:"true", mode:"scanner", eventIds:id, marketType, page:"1", perPage:"1000",
    });
}

async function requestOnce(page, url, deadline) {
    return page.evaluate(async ({url, origin, deadline}) => {
        if (location.origin !== origin || /sign.?in|login/i.test(location.pathname)) return {code:"SIGN_IN"};
        const left = deadline - Date.now();
        if (left <= 0) return {code:"WINDOW_EXPIRED"};
        try {
            const response = await fetch(url, {method:"GET", credentials:"include", redirect:"error",
                signal:AbortSignal.timeout(Math.min(left, 25000))});
            if (response.status === 401) return {code:"SIGN_IN"};
            if (response.status === 403) return {code:"ACCESS_DENIED"};
            if (response.status === 429) return {code:"RATE_LIMIT"};
            if (!response.ok || !response.headers.get("content-type")?.includes("json")) return {code:"READ_FAILED"};
            return {data:await response.json(), at:Date.now()};
        } catch {
            return {code:"READ_FAILED"};
        }
    }, {url, origin, deadline});
}

function price(value) {
    return (typeof value === "number" || typeof value === "string") &&
        Number.isFinite(Number(value)) && Number(value)>1 ? Number(value) : null;
}

function record(raw, side, at) {
    const half = side === "over" ? "Over" : "Under";
    const modelPrices = (raw.models ?? []).filter(m=>Number(m.modelGroup)===3 && m.modelName)
        .map(m=>[m.modelName,Object.fromEntries([
            ["base",price(m["fair"+half+"Odds"])],
            ...HORIZONS.map(h=>[h,price(m[h+"Fair"+half+"Odds"])]),
        ].filter(([,value])=>value!==null))]);
    const theoFairOdds = Object.fromEntries(modelPrices.filter(([,v])=>Object.keys(v).length).sort());
    const books = Object.fromEntries((raw.bookmakers ?? []).filter(b=>typeof b.source==="string")
        .map(b=>[b.source,price(b[side+"Odds"])]).filter(([,value])=>value!==null).sort());
    // The scanner has a single fair price for the over, including when the book offers an under.
    const scannerFairOdds = side === "over" ? price(raw.scannerFairOdds) : null;
    if (scannerFairOdds===null && !Object.keys(theoFairOdds).length && !Object.keys(books).length) return null;
    return {playerId:String(raw.playerId), playerName:raw.playerName, teamName:raw.teamName, marketType:raw.marketType,
        line:Number(raw.line), side, at, scannerHorizon:raw.scannerHorizon ?? null, scannerFairOdds,
        scannerModelName:raw.scannerModelName ?? null, scannerFellBack:raw.scannerFellBack === true, theoFairOdds, books};
}

function normalize(rows, at) {
    const unique = new Map(), conflicts = new Set();
    let invalid = 0;
    for (const raw of rows) {
        if (!/^\d+$/.test(String(raw.playerId)) || typeof raw.playerName!=="string" || !raw.playerName.trim() ||
            !["number","string"].includes(typeof raw.line) || !String(raw.line).trim() ||
            !Number.isFinite(Number(raw.line)) || Number(raw.line)<0) {
            invalid++;
            continue;
        }
        for (const side of ["over","under"]) {
            const row = record(raw,side,at);
            if (!row) continue;
            const key = JSON.stringify([row.playerId,row.line,side]); // market and match are fixed per page
            if (unique.has(key) && JSON.stringify(unique.get(key))!==JSON.stringify(row)) conflicts.add(key);
            else unique.set(key,row);
        }
    }
    return {rows:[...unique].filter(([key])=>!conflicts.has(key)).map(([,row])=>row),invalid,conflicts:conflicts.size};
}

function captureStatus(markets) {
    return markets.length===MARKETS.length && markets.every(m=>m.status==="done" && !m.conflicts && !m.invalid) ? "done" : "partial";
}

async function captureFullLadder(page, fixture, {now=Date.now,request=requestOnce,marketTypes=MARKETS}={}) {
    const [earliest,deadline] = windowFor(fixture);
    if (now()<earliest || now()>=deadline) throw new Error("WINDOW_EXPIRED");
    const markets = [], rows = [];
    for (const marketType of marketTypes) {
        if (now()>=deadline) break;
        const result = await request(page,requestPath(String(fixture.id),marketType),deadline)
            .catch(()=>({code:"READ_FAILED"}));
        const data = result?.data;
        const raw = Array.isArray(data?.data) ? data.data : [];
        const pagination = data?.pagination;
        const received = new Date(result?.at);
        const at = Number.isFinite(received.getTime()) ? received.toISOString() : null;
        const validTime = at && result.at>=earliest && result.at<=deadline;
        let status = result?.code && (stop.has(result.code) || result.code==="WINDOW_EXPIRED") ? result.code : "READ_FAILED";
        let stats = {};
        if (data) {
            if (!validTime) status = "WINDOW_EXPIRED";
            else if (!Array.isArray(data.data) || !Number.isSafeInteger(pagination?.totalCount) ||
                     pagination.totalCount<raw.length || pagination.currentPage!==1 ||
                     pagination.totalPages>1 || ![0,1].includes(pagination.totalPages) ||
                     pagination.hasNextPage || (pagination.totalPages===0 && pagination.totalCount!==0)) status = "INCOMPLETE_PAGE";
            else if (raw.some(r=>String(r?.matchId)!==String(fixture.id))) status = "MIXED_FIXTURE";
            else if (raw.some(r=>r.marketType!==marketType)) status = "MIXED_MARKET";
            else {
                try {
                    const clean = normalize(raw,at);
                    stats = {distinct:clean.rows.length,invalid:clean.invalid,conflicts:clean.conflicts};
                    rows.push(...clean.rows);
                    status = "done";
                } catch {
                    status = "ROW_SCHEMA";
                }
            }
        }
        markets.push({marketType,status,at,pagination:pagination ? {
            currentPage:pagination.currentPage, totalPages:pagination.totalPages, totalCount:pagination.totalCount,
        } : null, raw, ...stats});
        if (stop.has(status)) break;
    }
    const {id,start,tournamentId,home,away} = fixture;
    return {schemaVersion:1,capture_kind:KIND,fixture:{id,start,tournamentId,home,away},status:captureStatus(markets),markets,rows};
}

function targetFor(folder, fixture) {
    return path.join(folder,String(fixture.id),`${KIND}-${fixture.start}.json.gz`);
}

function readCapture(target,fixture) {
    let capture;
    try {
        capture = JSON.parse(gunzipSync(fs.readFileSync(target)));
    } catch (error) {
        if (error.code==="ENOENT") return null;
        throw new Error("CAPTURE_READ_FAILED");
    }
    if (capture?.schemaVersion!==1 || capture.capture_kind!==KIND ||
        String(capture.fixture?.id)!==String(fixture.id) || capture.fixture?.start!==fixture.start ||
        !Array.isArray(capture.markets) || !Array.isArray(capture.rows)) throw new Error("CAPTURE_SCHEMA");
    return capture;
}

function retryMarkets(capture) {
    if (capture.status!=="partial" || capture.retryStartedAt || capture.markets.some(m=>stop.has(m.status))) return [];
    return MARKETS.filter(type=>capture.markets.some(m=>m.marketType===type && retryable.has(m.status)));
}

function dueFixtures(fixtures, folder, now) {
    return fixtures.filter(f=>{
        const [earliest,deadline] = windowFor(f);
        if (now<earliest || now>=deadline) return false;
        const capture = readCapture(targetFor(folder,f),f);
        return !capture || retryMarkets(capture).length>0;
    }).sort((a,b)=>a.start-b.start);
}

function saveCapture(target, capture, replace=false) {
    const scratch = target+"."+randomUUID()+".tmp";
    fs.mkdirSync(path.dirname(target),{recursive:true});
    try {
        fs.writeFileSync(scratch,gzipSync(JSON.stringify(capture)),{flag:"wx"});
        if (replace) fs.renameSync(scratch,target);
        else fs.linkSync(scratch,target);
    } catch (error) {
        if (replace || error.code!=="EEXIST") throw error;
    } finally {
        fs.rmSync(scratch,{force:true});
    }
}

function mergeRetry(saved, retry) {
    const updates = new Map(retry.markets.map(m=>[m.marketType,m]));
    const markets = saved.markets.map(m=>updates.has(m.marketType) ?
        {...updates.get(m.marketType),priorAttempt:m} : m);
    const rows = saved.rows.filter(r=>!updates.has(r.marketType)).concat(retry.rows);
    return {...saved,status:captureStatus(markets),markets,rows};
}

async function captureDueTheo(page, fixtures, folder, options={}) {
    const now = options.now ?? Date.now;
    const summary = {done:0,partial:0,rows:0};
    for (const fixture of dueFixtures(fixtures,folder,now())) {
        if (now()>=windowFor(fixture)[1]) continue;
        const target = targetFor(folder,fixture);
        const saved = readCapture(target,fixture);
        const marketTypes = saved ? retryMarkets(saved) : MARKETS;
        if (!marketTypes.length) continue;
        if (saved) {
            // The fixture collector owns the task lock. Record the attempt before the HTTP calls.
            saved.retryStartedAt = new Date(now()).toISOString();
            saveCapture(target,saved,true);
        }
        const attempt = await captureFullLadder(page,fixture,{...options,marketTypes});
        const capture = saved ? mergeRetry(saved,attempt) : attempt;
        saveCapture(target,capture,!!saved);
        summary[capture.status]++;
        summary.rows+=attempt.rows.length;
        if (attempt.markets.some(m=>stop.has(m.status))) break;
    }
    return summary;
}

module.exports = {captureFullLadder,captureDueTheo,dueFixtures};

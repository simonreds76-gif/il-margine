"use strict";
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {gunzipSync} = require("node:zlib");
const {captureDueTheo,captureFullLadder,dueFixtures} = require("../statshub-theo-full-ladder.cjs");
const sample = require("./fixtures/statshub-villarreal-rayo-theo-shots.json");

const fixture = {id:"16462544", start:1797088500, tournamentId:8,
    home:"Villarreal", away:"Rayo Vallecano"};
const at = fixture.start * 1000 - 50 * 60000;

test("uses three fixture-scoped one-page reads and preserves raw rows", async () => {
    const page = {};
    const calls = [];
    const result = await captureFullLadder(page, fixture, {now:()=>at, request:async (tab,path,deadline)=>{
        assert.equal(tab,page);
        assert.equal(deadline,fixture.start*1000-40*60000);
        const url = new URL(path,"https://www.statshub.com");
        assert.equal(url.pathname,"/api/value-bets-v4");
        const market = url.searchParams.get("marketType");
        assert.deepEqual(Object.fromEntries(url.searchParams),{
            group:"3",showAll:"true",mode:"scanner",eventIds:fixture.id,marketType:market,page:"1",perPage:"1000",
        });
        calls.push(market);
        const rows = sample.data.map(row=>({...row,marketType:market,
            scannerHorizon:market==="goalkeeperSaves"?null:row.scannerHorizon}));
        return {at:at+calls.length*1000,data:{...sample,data:[rows[0],rows[0],rows[1]]}};
    }});
    assert.deepEqual(calls,["shots","onTargetScoringAttempt","goalkeeperSaves"]);
    assert.equal(result.capture_kind,"theo-full-ladder");
    assert.equal(result.status,"done");
    assert.equal(result.markets[0].raw.length,3);
    assert.equal(result.markets[0].pagination.totalCount,311);
    const first = result.rows.find(r=>String(r.playerId)===String(sample.data[0].playerId)
        && r.line===sample.data[0].line && r.marketType==="shots" && r.side==="over");
    assert.equal(first.scannerHorizon,sample.data[0].scannerHorizon);
    assert.equal(first.scannerFairOdds,sample.data[0].scannerFairOdds);
    assert.equal(first.theoFairOdds["player-shots-model3"].base,sample.data[0].models[0].fairOverOdds);
    assert.ok(Object.keys(first.books).length);
    assert.equal(result.rows.filter(r=>r.marketType==="shots").length,4);
    assert.ok(result.rows.filter(r=>r.marketType==="goalkeeperSaves").every(r=>r.scannerHorizon===null));
    assert.ok(result.rows.filter(r=>r.side==="under").every(r=>r.scannerFairOdds===null));
});

test("rejects mixed fixtures and completed reads outside the window", async () => {
    const result = await captureFullLadder({},fixture,{now:()=>at,request:async (_,path)=>{
        if (path.includes("marketType=shots"))
            return {at,data:{...sample,data:[{...sample.data[0],matchId:1}]}};
        const marketType = new URL(path,"https://www.statshub.com").searchParams.get("marketType");
        return {at:fixture.start*1000-40*60000+1,data:{...sample,data:[{...sample.data[0],marketType}]}};
    }});
    assert.equal(result.status,"partial");
    assert.deepEqual(result.rows,[]);
    assert.deepEqual(result.markets.map(r=>r.status),["MIXED_FIXTURE","WINDOW_EXPIRED","WINDOW_EXPIRED"]);
    assert.equal(result.markets[1].raw.length,1);
    assert.equal(result.markets[1].at,new Date(fixture.start*1000-40*60000+1).toISOString());
    await assert.rejects(captureFullLadder({},fixture,{now:()=>at-11*60000,
        request:()=>assert.fail("Called before T-60")}),/WINDOW_EXPIRED/);
});

test("keeps an incomplete page and rejects conflicting copies without another call", async () => {
    const result = await captureFullLadder({},fixture,{now:()=>at,request:async (_,path)=>{
        const marketType = new URL(path,"https://www.statshub.com").searchParams.get("marketType");
        const original = {...sample.data[0],marketType};
        if (marketType==="shots") return {at,data:{...sample,data:[original],
            pagination:{...sample.pagination,totalPages:2,hasNextPage:true}}};
        if (marketType==="onTargetScoringAttempt") return {at,data:{...sample,data:[
            original,{...original,scannerFairOdds:original.scannerFairOdds+1},
        ]}};
        return {code:"RATE_LIMIT"};
    }});
    assert.equal(result.status,"partial");
    assert.equal(result.markets[0].status,"INCOMPLETE_PAGE");
    assert.equal(result.markets[0].raw.length,1);
    assert.equal(result.markets[1].conflicts,1);
    assert.ok(result.rows.every(r=>r.marketType==="onTargetScoringAttempt" && r.side==="under"));
    assert.equal(result.markets[2].status,"RATE_LIMIT");
});

for (const recovered of [true,false]) {
    test(`a saved partial retries only failed markets once (${recovered?"recovered":"failed again"})`, async t => {
        const folder = fs.mkdtempSync(path.join(os.tmpdir(),"theo-partial-retry-"));
        t.after(()=>fs.rmSync(folder,{recursive:true,force:true}));
        const file = path.join(folder,fixture.id,`theo-full-ladder-${fixture.start}.json.gz`);
        const load = ()=>JSON.parse(gunzipSync(fs.readFileSync(file)));
        const failed = "onTargetScoringAttempt";
        let time = at;
        const calls = [];
        const options = {now:()=>time,request:async (_,request)=>{
            const marketType = new URL(request,"https://www.statshub.com").searchParams.get("marketType");
            calls.push(marketType);
            if (time!==at) assert.equal(load().retryStartedAt,new Date(time).toISOString());
            if (marketType===failed && (time===at || !recovered)) return {code:"READ_FAILED"};
            return {at:time,data:{...sample,data:sample.data.map(row=>({...row,marketType}))}};
        }};
        await captureDueTheo({},[fixture],folder,options);
        const first = load();
        assert.equal(first.status,"partial");
        assert.deepEqual(calls,["shots",failed,"goalkeeperSaves"]);
        assert.deepEqual(dueFixtures([fixture],folder,fixture.start*1000-40*60000),[]);
        time += 2*60000;
        assert.deepEqual(dueFixtures([fixture],folder,time),[fixture]);
        await captureDueTheo({},[fixture],folder,options);
        const merged = load();
        assert.equal(merged.status,recovered?"done":"partial");
        assert.deepEqual(calls,["shots",failed,"goalkeeperSaves",failed]);
        assert.deepEqual(merged.markets.filter(m=>m.marketType!==failed),
            first.markets.filter(m=>m.marketType!==failed));
        assert.deepEqual(merged.rows.filter(r=>r.marketType!==failed),first.rows);
        const retry = merged.markets.find(m=>m.marketType===failed);
        assert.equal(retry.status,recovered?"done":"READ_FAILED");
        assert.equal(retry.at,recovered?new Date(time).toISOString():null);
        assert.equal(retry.priorAttempt.status,"READ_FAILED");
        assert.deepEqual(fs.readdirSync(path.dirname(file)),[path.basename(file)]);
        time += 60000;
        assert.deepEqual(dueFixtures([fixture],folder,time),[]);
        await captureDueTheo({},[fixture],folder,options);
        assert.equal(calls.length,4);
        assert.deepEqual(load(),merged);
    });
}

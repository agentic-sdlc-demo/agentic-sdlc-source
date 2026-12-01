import assert from "node:assert/strict";
import { test } from "node:test";

import { describeCheck, fieldsFor, formatConnectionsSummary, summarizeConnections } from "../lib/connections.ts";

test("each provider's form asks for what it signs in with", () => {
  const jiraCloud = fieldsFor({ name: "Jira Cloud", system: "jira", edition: "cloud" });
  assert.equal(jiraCloud.account?.required, true);
  assert.equal(jiraCloud.baseUrl, null);
  const jiraDc = fieldsFor({ name: "Jira Data Center", system: "jira", edition: "data_center" });
  assert.equal(jiraDc.account, null);
  assert.ok(jiraDc.baseUrl);
  const github = fieldsFor({ name: "GitHub", system: "github", edition: "cloud" });
  assert.equal(github.account, null);
  assert.equal(github.baseUrl, null);
  assert.equal(fieldsFor({ name: "Bitbucket Cloud", system: "bitbucket", edition: "cloud" }).account?.required, false);
  assert.ok(fieldsFor({ name: "GitHub Enterprise Server", system: "github", edition: "data_center" }).baseUrl);
});

test("a check reads as one line", () => {
  assert.equal(describeCheck({ status: "ok", account: "ada" }), "Signed in as ada");
  assert.equal(describeCheck({ status: "refused", reason: "unauthorized" }), "Refused: the token was not accepted");
  assert.match(describeCheck({ status: "untested", reason: "no site" }), /^Not checked: no site$/);
});

test("connection summary formats active connections and concise labels", () => {
  const providers = {
    jira_cloud: { name: "Jira Cloud", system: "jira", edition: "cloud" },
    jira_dc: { name: "Jira Data Center", system: "jira", edition: "data_center" },
    github: { name: "GitHub", system: "github", edition: "cloud" },
    bitbucket_cloud: { name: "Bitbucket Cloud", system: "bitbucket", edition: "cloud" },
    confluence_cloud: { name: "Confluence Cloud", system: "confluence", edition: "cloud" },
  };
  const none = summarizeConnections({ connections: [], providers });
  assert.deepEqual(none, { connected: 0, total: 5, names: [], labels: [] });
  assert.equal(formatConnectionsSummary(none), "No active connections");

  const one = summarizeConnections({
    connections: [{ provider: "github", account: "ada" }],
    providers,
  });
  assert.equal(formatConnectionsSummary(one), "1 connection · GitHub");

  const two = summarizeConnections({
    connections: [
      { provider: "jira_cloud", account: "ada@example.test" },
      { provider: "github", account: "ada" },
      { provider: "github", account: "ada" },
      { provider: "unknown_provider" },
    ],
    providers,
  });
  assert.deepEqual(two, {
    connected: 2,
    total: 5,
    names: ["Jira Cloud", "GitHub"],
    labels: ["Jira", "GitHub"],
  });
  assert.equal(formatConnectionsSummary(two), "2 connections · Jira, GitHub");

  const bothJiras = summarizeConnections({
    connections: [{ provider: "jira_cloud" }, { provider: "jira_dc" }],
    providers,
  });
  assert.equal(formatConnectionsSummary(bothJiras), "2 connections · Jira Cloud, Jira Data Center");

  const four = summarizeConnections({
    connections: [
      { provider: "jira_cloud" },
      { provider: "github" },
      { provider: "bitbucket_cloud" },
      { provider: "confluence_cloud" },
    ],
    providers,
  });
  assert.equal(formatConnectionsSummary(four), "4 connections · Jira, GitHub, Bitbucket +1");
});

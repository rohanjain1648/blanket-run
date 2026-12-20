#!/usr/bin/env node
import { App } from "aws-cdk-lib";
import { BlanketRunStack } from "../lib/stack";

const app = new App();
new BlanketRunStack(app, "BlanketRun", {
  env: { account: process.env.CDK_DEFAULT_ACCOUNT, region: process.env.CDK_DEFAULT_REGION ?? "ap-south-1" },
  description: "Blanket Run: winter clothing deliveries for night shelters (Winter Hacks)",
});

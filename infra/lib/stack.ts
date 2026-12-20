import * as path from "path";
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps } from "aws-cdk-lib";
import * as apigw from "aws-cdk-lib/aws-apigatewayv2";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as events from "aws-cdk-lib/aws-events";
import * as targets from "aws-cdk-lib/aws-events-targets";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as s3deploy from "aws-cdk-lib/aws-s3-deployment";
import { Construct } from "constructs";

export class BlanketRunStack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    // One table holds points, bundles, shelters, claims and the event ledger.
    const table = new dynamodb.Table(this, "Table", {
      partitionKey: { name: "pk", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "sk", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      timeToLiveAttribute: "ttl",
      removalPolicy: RemovalPolicy.DESTROY,
    });

    const code = lambda.Code.fromAsset(path.join(__dirname, "..", "..", "backend"), {
      exclude: ["tests", "tests/*", "**/__pycache__", "*.pyc", ".pytest_cache", "local_server.py"],
    });
    const modelId = this.node.tryGetContext("bedrockModelId") ?? "apac.amazon.nova-lite-v1:0";
    const env = {
      TABLE_NAME: table.tableName,
      USE_BEDROCK: "1",
      BEDROCK_MODEL_ID: modelId,
      DEMO_MODE: this.node.tryGetContext("demoMode") ?? "1",
      LEASE_SECONDS: String(45 * 60),
    };

    const api = new lambda.Function(this, "ApiFn", {
      runtime: lambda.Runtime.PYTHON_3_12,
      architecture: lambda.Architecture.ARM_64,
      handler: "blanketrun.handler.http",
      code,
      memorySize: 512,
      timeout: Duration.seconds(20),
      environment: env,
      tracing: lambda.Tracing.ACTIVE,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });

    const sweeper = new lambda.Function(this, "SweeperFn", {
      runtime: lambda.Runtime.PYTHON_3_12,
      architecture: lambda.Architecture.ARM_64,
      handler: "blanketrun.handler.sweep",
      code,
      memorySize: 256,
      timeout: Duration.seconds(60),
      environment: env,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });

    table.grantReadWriteData(api);
    table.grantReadWriteData(sweeper);
    api.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:InvokeModel", "bedrock:Converse"],
        resources: ["*"], // inference profiles route across regions; narrow this for production
      }),
    );

    // Expired holds go back to stock and tonight's lows refresh every 5 minutes.
    new events.Rule(this, "SweepEvery5Min", {
      schedule: events.Schedule.rate(Duration.minutes(5)),
      targets: [new targets.LambdaFunction(sweeper)],
    });

    const httpApi = new apigw.HttpApi(this, "HttpApi", {
      defaultIntegration: new HttpLambdaIntegration("ApiIntegration", api),
    });

    // Static frontend on S3 behind CloudFront; /api/* goes to API Gateway on the same origin.
    const site = new s3.Bucket(this, "Site", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });
    const apiDomain = `${httpApi.apiId}.execute-api.${this.region}.amazonaws.com`;
    const dist = new cloudfront.Distribution(this, "Cdn", {
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(site),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      additionalBehaviors: {
        "/api/*": {
          origin: new origins.HttpOrigin(apiDomain),
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
        },
      },
    });
    new s3deploy.BucketDeployment(this, "DeploySite", {
      sources: [s3deploy.Source.asset(path.join(__dirname, "..", "..", "frontend"))],
      destinationBucket: site,
      distribution: dist,
      distributionPaths: ["/*"],
    });

    new CfnOutput(this, "AppUrl", { value: `https://${dist.distributionDomainName}` });
    new CfnOutput(this, "ApiUrl", { value: httpApi.apiEndpoint });
    new CfnOutput(this, "TableName", { value: table.tableName });
  }
}

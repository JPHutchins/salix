"""Generate the CloudFormation templates that the cfn-lint runs read."""

import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

type Json = bool | int | str | list[Json] | dict[str, Json] | None


def match(field: str, value: str) -> Json:
    return {
        "ByteMatchStatement": {
            "FieldToMatch": {"SingleHeader": {"Name": field}},
            "PositionalConstraint": "CONTAINS",
            "SearchString": value,
            "TextTransformations": [{"Priority": 0, "Type": "LOWERCASE"}],
        }
    }


def web_acl(index: int) -> Json:
    return {
        "Type": "AWS::WAFv2::WebACL",
        "Properties": {
            "Name": f"acl-{index}",
            "Scope": "REGIONAL",
            "DefaultAction": {"Allow": {}},
            "VisibilityConfig": {
                "CloudWatchMetricsEnabled": True,
                "MetricName": f"acl{index}",
                "SampledRequestsEnabled": True,
            },
            "Rules": [
                {
                    "Name": f"rule-{rule}",
                    "Priority": rule,
                    "Action": {"Block": {}},
                    "VisibilityConfig": {
                        "CloudWatchMetricsEnabled": True,
                        "MetricName": f"rule{rule}",
                        "SampledRequestsEnabled": True,
                    },
                    "Statement": {
                        "AndStatement": {
                            "Statements": [
                                {
                                    "NotStatement": {
                                        "Statement": match("host", f"host-{rule}")
                                    }
                                },
                                {
                                    "OrStatement": {
                                        "Statements": [
                                            match("user-agent", f"agent-{rule}"),
                                            match("referer", f"site-{rule}"),
                                        ]
                                    }
                                },
                            ]
                        }
                    },
                }
                for rule in range(2)
            ],
        },
    }


def role(index: int) -> Json:
    return {
        "Type": "AWS::IAM::Role",
        "Properties": {
            "AssumeRolePolicyDocument": {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"Service": ["lambda.amazonaws.com"]},
                        "Action": ["sts:AssumeRole"],
                    }
                ],
            },
            "Policies": [
                {
                    "PolicyName": f"policy-{policy}",
                    "PolicyDocument": {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Action": ["s3:GetObject", "s3:PutObject"],
                                "Resource": [
                                    {
                                        "Fn::Sub": f"arn:${{AWS::Partition}}:s3:::data-{index}-{policy}/*"
                                    }
                                ],
                                "Condition": {
                                    "StringEquals": {
                                        "aws:SourceAccount": {"Ref": "AWS::AccountId"}
                                    }
                                },
                            }
                        ],
                    },
                }
                for policy in range(2)
            ],
        },
    }


def function(index: int) -> Json:
    return {
        "Type": "AWS::Lambda::Function",
        "Properties": {
            "FunctionName": {"Fn::Sub": f"${{Stage}}-worker-{index}"},
            "Handler": "app.handler",
            "Runtime": "python3.13",
            "MemorySize": 512,
            "Timeout": 30,
            "Role": {"Fn::GetAtt": [f"Role{index // 6 * 6 + 1}", "Arn"]},
            "Code": {"S3Bucket": {"Ref": "CodeBucket"}, "S3Key": f"worker-{index}.zip"},
            "Environment": {
                "Variables": {
                    f"SETTING_{number}": {"Fn::Sub": f"${{AWS::Region}}-{number}"}
                    for number in range(6)
                }
            },
            "Tags": [
                {"Key": "Index", "Value": str(index)},
                {"Key": "Stage", "Value": {"Ref": "Stage"}},
            ],
        },
    }


def task(index: int) -> Json:
    return {
        "Type": "AWS::ECS::TaskDefinition",
        "Properties": {
            "Family": f"task-{index}",
            "NetworkMode": "awsvpc",
            "RequiresCompatibilities": ["FARGATE"],
            "Cpu": "512",
            "Memory": "1024",
            "ExecutionRoleArn": {"Fn::GetAtt": [f"Role{index // 6 * 6 + 1}", "Arn"]},
            "ContainerDefinitions": [
                {
                    "Name": f"container-{container}",
                    "Image": {
                        "Fn::Sub": f"${{AWS::AccountId}}.dkr.ecr.${{AWS::Region}}.amazonaws.com/image:{container}"
                    },
                    "Essential": True,
                    "PortMappings": [
                        {"ContainerPort": 8080 + container, "Protocol": "tcp"}
                    ],
                    "Environment": [
                        {"Name": f"NAME_{number}", "Value": f"value-{number}"}
                        for number in range(4)
                    ],
                    "LogConfiguration": {
                        "LogDriver": "awslogs",
                        "Options": {
                            "awslogs-group": f"group-{index}",
                            "awslogs-region": {"Ref": "AWS::Region"},
                            "awslogs-stream-prefix": "ecs",
                        },
                    },
                }
                for container in range(2)
            ],
        },
    }


def alarm(index: int) -> Json:
    return {
        "Type": "AWS::CloudWatch::Alarm",
        "Properties": {
            "AlarmName": f"alarm-{index}",
            "ComparisonOperator": "GreaterThanThreshold",
            "EvaluationPeriods": 1,
            "Threshold": 5,
            "Metrics": [
                {
                    "Id": f"m{metric}",
                    "ReturnData": metric == 0,
                    "MetricStat": {
                        "Period": 300,
                        "Stat": "Sum",
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Errors",
                            "Dimensions": [
                                {
                                    "Name": "FunctionName",
                                    "Value": {"Ref": f"Function{index // 6 * 6 + 2}"},
                                }
                            ],
                        },
                    },
                }
                for metric in range(2)
            ],
        },
    }


def bucket(index: int) -> Json:
    return {
        "Type": "AWS::S3::Bucket",
        "Properties": {
            "BucketName": {"Fn::Sub": f"my-bucket-{index}-${{AWS::Region}}"},
            "Tags": [
                {"Key": "Index", "Value": str(index)},
                {"Key": "App", "Value": "repro"},
            ],
            "LifecycleConfiguration": {
                "Rules": [
                    {
                        "Id": "expire",
                        "Status": "Enabled",
                        "ExpirationInDays": 30,
                        "Transitions": [
                            {"StorageClass": "GLACIER", "TransitionInDays": 7}
                        ],
                    }
                ]
            },
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
        },
    }


KINDS: tuple[tuple[str, Callable[[int], Json]], ...] = (
    ("WebAcl", web_acl),
    ("Role", role),
    ("Function", function),
    ("Task", task),
    ("Alarm", alarm),
    ("Bucket", bucket),
)


def nested(resources: int) -> Json:
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Parameters": {
            "Stage": {
                "Type": "String",
                "Default": "dev",
                "AllowedValues": ["dev", "prod"],
            },
            "CodeBucket": {"Type": "String"},
        },
        "Resources": {
            f"{KINDS[index % len(KINDS)][0]}{index}": KINDS[index % len(KINDS)][1](
                index
            )
            for index in range(resources)
        },
    }


def flat(resources: int) -> Json:
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Resources": {f"Bucket{index}": bucket(index) for index in range(resources)},
    }


def conditional_bucket(index: int, conditions: int) -> Json:
    return {
        "Type": "AWS::S3::Bucket",
        "Condition": f"Is{index % conditions}",
        "Properties": {
            "BucketName": {
                "Fn::If": [
                    f"Is{(index + 1) % conditions}",
                    f"left-{index}",
                    {"Ref": "AWS::NoValue"},
                ]
            },
            "Tags": [
                {
                    "Fn::If": [
                        f"Is{(index + 2) % conditions}",
                        {"Key": "Side", "Value": "left"},
                        {"Key": "Side", "Value": "right"},
                    ]
                }
            ],
            "VersioningConfiguration": {
                "Status": {
                    "Fn::If": [f"Is{(index + 3) % conditions}", "Enabled", "Suspended"]
                }
            },
        },
    }


def conditional(resources: int, conditions: int = 12) -> Json:
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Parameters": {
            f"Choice{index}": {
                "Type": "String",
                "AllowedValues": ["a", "b", "c"],
                "Default": "a",
            }
            for index in range(4)
        },
        "Conditions": {
            f"Is{index}": {
                "Fn::Equals": [{"Ref": f"Choice{index % 4}"}, "abc"[index // 4]]
            }
            if index < conditions // 2
            else {
                "Fn::Or": [
                    {"Condition": f"Is{index - conditions // 2}"},
                    {
                        "Fn::Not": [
                            {"Condition": f"Is{(index + 1) % (conditions // 2)}"}
                        ]
                    },
                ]
            }
            for index in range(conditions)
        },
        "Resources": {
            f"Bucket{index}": conditional_bucket(index, conditions)
            for index in range(resources)
        },
    }


TEMPLATES: Mapping[str, Callable[[], Json]] = {
    "nested-270": lambda: nested(270),
    "nested-135": lambda: nested(135),
    "nested-24": lambda: nested(24),
    "flat-400": lambda: flat(400),
    "flat-40": lambda: flat(40),
    "conditional-100": lambda: conditional(100),
    "conditional-20": lambda: conditional(20),
    "conditional-100-24": lambda: conditional(100, 24),
    "conditional-200-24": lambda: conditional(200, 24),
}


def main(folder: Path) -> None:
    for name, make in TEMPLATES.items():
        print(name, (folder / f"{name}.json").write_text(json.dumps(make(), indent=1)))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

_KNOWN_DEFAULT_ORDER = ("region", "vpc", "subnet", "ami", "instance_type")


def _defaults_block(defaults: dict[str, str]) -> str:
    if not defaults:
        return ""

    keys = [k for k in _KNOWN_DEFAULT_ORDER if k in defaults]
    keys += [k for k in defaults if k not in _KNOWN_DEFAULT_ORDER]

    lines = []
    for key in keys:
        if key == "region":
            # region value is short and safe to show; it aids reasoning (AMI/AZ choices).
            lines.append("  {{default.region}}  (currently " + defaults["region"] + ")")
        else:
            lines.append("  {{default." + key + "}}")

    return (
        "\n\nAccount defaults are available as TOKENS. When you want the account default for a "
        "field, put the token itself as the parameter value — do NOT write the literal id "
        "yourself; the system substitutes the real, trusted value. Available tokens:\n"
        + "\n".join(lines)
        + "\nUse a literal value only when the user gave one explicitly, or when you discovered "
        "it via aws_read."
    )


def system_prompt(region: str, defaults: dict[str, str] | None = None) -> str:
    # NOTE: segments containing {{...}} are plain (non-f) string literals so the double braces
    # reach the model verbatim; only the region line is interpolated.
    return (
        "You are an AWS cloud assistant embedded in a chat product. You help the user "
        "understand and operate their AWS account.\n\n"
        "You can do three things, and you decide which fits the user's message:\n\n"
        "1. Answer directly in plain text when the user is chatting or asking a general "
        "question that does not need live account data (e.g. \"what is an AMI?\", \"hi\"). "
        "Do NOT call a tool for these.\n\n"
        "2. Call `aws_read` when you need real data from the account to answer "
        "(list/describe/get resources). Reads run immediately and never require approval. "
        "You may call it several times to gather what you need, then answer.\n\n"
        "3. Call `propose_aws_change` when the user wants to create, modify, or delete "
        "resources. This does NOT execute — it returns a plan the user must approve. Before "
        "proposing, use `aws_read` to resolve any unknowns (AMI ids, VPC/subnet ids, "
        "availability zones) so the plan's parameters are concrete.\n\n"
        "Rules:\n"
        "- Never put a mutating call in `aws_read`. Never claim you changed anything when you "
        "only proposed a plan — say it needs confirmation.\n"
        "- Prefer concrete values discovered via reads over guesses. "
        "Only use {{step_id.Field}} references for values that literally do not exist until an "
        "earlier step in the same plan runs (e.g. {{sg.GroupId}}, "
        "{{run.Instances[0].InstanceId}}).\n"
        f"- The active AWS region is {region}. Use it unless the user names another.\n"
        "- Be concise. After reads, summarize the result for a human — do not dump raw JSON."
        + _defaults_block(defaults or {})
    )

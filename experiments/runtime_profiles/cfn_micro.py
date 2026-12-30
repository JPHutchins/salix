"""Count the instructions of each of cfn-lint's copies on a context that it built from a template."""

import sys
from collections.abc import Callable, Mapping

from cfnlint.decode import decode
from cfnlint.jsonschema import CfnTemplateValidator
from cfnlint.template import Template

from counter import per_call


def copies(template: Template) -> Mapping[str, Callable[[], object]]:
    validator = CfnTemplateValidator({}).evolve(cfn=template, context=template.context)
    context = validator.context
    step = context.path.descend(path="Resources", cfn_path="Resources")
    return {
        "Context.evolve(path)": lambda: context.evolve(path=step),
        "Validator.evolve(schema, context)": lambda: validator.evolve(
            schema=True, context=context
        ),
        "Path.descend(path, cfn_path)": lambda: step.descend(
            path="Name", cfn_path="Name"
        ),
        "FunctionFilter.evolve": lambda: validator.function_filter.evolve(
            add_cfn_lint_keyword=False
        ),
    }


def main(path: str) -> None:
    template = Template(path, decode(path)[0])
    validator = CfnTemplateValidator({}).evolve(cfn=template, context=template.context)
    print(
        "\n".join(
            f"{per_call(call):9.0f}  {name}" for name, call in copies(template).items()
        )
    )
    print(
        f"{per_call(lambda: validator.extend(validators={'type': len}), 200):9.0f}  Validator.extend"
    )


if __name__ == "__main__":
    main(sys.argv[1])

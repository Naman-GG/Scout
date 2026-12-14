"""Retry only model generation, never the tool or any downstream side effects."""
from groq import BadRequestError
from pydantic import ValidationError


class InvalidModelOutput(ValueError):
    pass


def generate(runnable, messages, validate=lambda value: value):
    system, *rest = messages
    feedback = ""
    for attempt in range(3):
        try:
            value = runnable.invoke([(system[0], system[1] + feedback), *rest])
            if value is None:
                raise ValueError
            return validate(value)
        except BadRequestError as exc:
            body = exc.body if isinstance(exc.body, dict) else {}
            error = body.get("error", body)
            if not isinstance(error, dict) or error.get("code") not in {"json_validate_failed", "tool_use_failed"}:
                raise
            reason = "The provider rejected the output format."
        except ValidationError as exc:
            reason = "Schema errors: " + ", ".join(
                f"{'.'.join(map(str, e['loc']))} ({e['type']})" for e in exc.errors()[:4]
            )
        except InvalidModelOutput as exc:
            reason = str(exc)
        except ValueError:
            # Includes LangChain OutputParserException. Never echo raw model text.
            reason = "The response could not be parsed."
        feedback = f"\nCorrection {attempt + 1}: {reason} Regenerate the entire response following the required schema."
    raise InvalidModelOutput("Groq returned invalid output after three attempts. Please retry the search.")

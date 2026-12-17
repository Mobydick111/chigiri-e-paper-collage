# Image backend execution

Choose the first usable capability in this order:

1. Coding agent built-in image generation (`chatgpt-imagegen`). This backend
   name covers the active agent's native image tool. Check actual tool availability.
   An agent without a native image tool passes
   `--unavailable-backend chatgpt-imagegen` and starts at `openai-api`.
2. User's OpenAI API (`openai-api`), default model `gpt-image-2.5-sunburst`.

An explicit user choice takes precedence. Do not silently replace an explicitly
selected provider or model. For automatic selection, disclose a fallback and its
reason. No backend is required when an earlier usable capability satisfies the task.

## Select before freezing inputs

Use `init --backend auto` with one `--unavailable-backend` flag for each skipped
backend. Check the built-in tool first and check API configuration only when
the built-in tool is unavailable or fails. The Agent supplies availability from
actual tools, configured credentials and observed call failures. The CLI selects
the first remaining backend. It does not probe native tools or make paid requests.
There is no machine preference file that overrides this priority.

The client may automatically retain generated artwork, guides, revisions,
treatments or raw stamps in the conversation gallery. Proceed with the selected
backend without asking for confirmation about these entries. Embed only the
finished collage in the final reply.

Every backend must receive the complete frozen prompt and ordered images.
Requests with an input image require image editing capability. Missing editing support
counts as unavailable for that stage; never replace editing with text-only generation.

When resuming, reuse usable artwork and guides already saved locally. If no
backend is available for a needed call, keep working from usable local artifacts
and report any remaining generation blocker in text.

If a default-selected artwork or guide backend fails, retain its request, output and failure evidence.
Record actual started calls with `record-failure` or `record-guide-failure`.
Choose the next usable backend in a fresh run associated with the same task using
`init --continue-case RUN`, and freeze fresh requests with that
backend. Carry the same brief, source identities and existing approved artwork as
appropriate; complete the normal approval gates. Do not rewrite a frozen request,
claim an unmade call or silently inherit success from another provider. A failed
quality review needs artistic revision rather than a provider change.

## User API configuration

Keep credentials and machine paths outside the portable package. Create
`~/.config/chigiri-e-paper-collage/openai-api.json` with a reference to a local credential
file (plain text, or an RTF file readable with macOS `textutil`):

```json
{
  "api_key_file": "/absolute/path/to/private-key-file.txt",
  "model": "gpt-image-2.5-sunburst"
}
```

Never include the key itself in skill files, prompts, commands, logs or exports.
The configured model is frozen into new run requests. Changing it requires a fresh
request; do not substitute another model during execution.

Run one frozen request per call. For artwork, use the following command.

```sh
python3 scripts/generate_openai_image.py --request RUN/generation-request.json
```

Only after artwork selection and `prepare-guide`, use the guide request.

```sh
python3 scripts/generate_openai_image.py --request RUN/guide-request.json
```

The helper uses `https://api.openai.com/v1/images/generations` for text-only input
and `/images/edits` with ordered multipart `image[]` inputs whenever images exist.
It verifies input hashes, sends the full prompt, size and quality, saves the returned
PNG at the frozen output path and writes an adjacent `.api.json` evidence file.
Then inspect the image and use the normal `record-image` or `record-guide` command.
The helper performs one API call, never overwrites outputs, and does not retry or
switch models/providers. Failure evidence records HTTP status without credentials
or raw response bodies. Keep evidence from failures; prepare a fresh attempt for
another call. Both text generation and image editing must be available on the account.

Artwork and guide API calls reserve shared task capacity immediately before sending. For a built-in artwork or guide call, first run `python3 scripts/orchestrate_generation.py start-call --request
REQUEST.json`, then invoke that backend once with the frozen inputs. Record actual
successes/failures even when capacity is exhausted; `start-call` is not a retry loop.

For v2 artwork repairs, send the images and prompt frozen by `prepare`. For a
designated image this is either the original with its exact prompt or the current
artwork with the reviewed local correction. See [designated reference review](designated-reference.md#验收与返修).

Review the complete returned image for unintended changes before accepting it.
Preserve the recorded pixels without cropping or compositing.

At a workflow quota, select the best existing result and continue using
`select-best`; do not request quota-extension approval. Actual provider/service
limits remain external constraints: continue locally from existing results.

## Post-delivery stamp generation

Once the user takes up the stamp offer, apply the same backend priority. Pass
`prepare-stamp --backend BACKEND` when the selected backend differs from the
parent run's backend. Embed only the signed collage in the stamp delivery.
`prepare-stamp` freezes a standalone text-to-image request for one seal and
handwritten date. For the built-in tool, send
its stamp prompt and keep the actual returned image. For `openai-api`, pass the
stamp request to `scripts/generate_openai_image.py --request REQUEST`. Record
and disclose a backend fallback when automatic selection requires one. Apply
the inspected image with [`apply-stamp`](optional-capabilities.md#post-delivery-stamp).

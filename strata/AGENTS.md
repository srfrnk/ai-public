# Strata Project Imperatives

## Offline-First Requirement (Non-Negotiable)

Strata MUST be completely independent of the internet for **all models and modes** after the Docker image is built or a model's weights/engine are downloaded once.

1. **Bake or persist every engine and artifact**:
   - Every model profile in `config/strata.yaml` MUST have its engine/shape binary baked into the `strata` Docker image (`/opt/strata/components/engine/` or `/opt/strata/components/shapes/<shape>/` via `/mnt/data/code/Strata/tools/docker/Dockerfile.src`) **and/or** persisted in a named Docker volume mounted in `tools/strata_cli.py`.
   - Never rely on ephemeral container writable layers (`docker run --rm`) to hold downloaded engines, tokenizers, or runtime state.
2. **Zero runtime network dependencies in CLI helpers**:
   - Never run `apk add`, `apt-get`, `pip install`, `curl`, or `wget` inside `tools/strata_cli.py` helper containers (e.g., `api-monitor`, `patch-sampling`, `start`).
   - Use the bundled Python (`/opt/strata/terminal/python/bin/python3`) and tools already inside the local `strata` image.
3. **Checklist when adding a new model profile to `config/strata.yaml`**:
   - Verify its shape engine is built and packaged in `Dockerfile.src` (`BUILD_<SHAPE>=1`).
   - Add its persistent shape-engine volume mapping in `shape_engine_volumes` in `tools/strata_cli.py`.
   - Confirm `strata start` / `strata restart` succeeds with network disconnected.

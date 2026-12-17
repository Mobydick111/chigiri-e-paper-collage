# Current workflow benchmark

From the repository root, run the benchmark with the project's Python dependencies installed.

```bash
python3 tools/benchmark_current.py --output /tmp/chigiri-current-runtime --repeats 3 --large-memory
```

Choose a fresh output directory for each run. The two-piece fixture measures stock search,
cached planning and search, selection, preflight, initial and repeated assembly,
single-piece revision, and final placement. It checks repeat pixels and cache reuse.
Reports include raw samples, medians, memory probes and source hashes.

The benchmark uses synthetic stock and local stand-ins for image generation and review.
For the meaning of production timing categories and separate model measurements, see
[performance measurement](../skills/chigiri-e-paper-collage/references/performance.md).

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BetaPublishTests(unittest.TestCase):
    def test_publish_and_ci_explicitly_support_beta_without_latest_fallback(self):
        publish = (ROOT/'.github/workflows/npm-publish.yml').read_text(encoding='utf8')
        ci = (ROOT/'.github/workflows/ci.yml').read_text(encoding='utf8')
        self.assertIn('branches: [main, nightly, beta, theta]', publish)
        # Branch pushes are gated once, inside the publish workflow; CI covers PRs.
        self.assertNotIn('branches: [main, nightly, beta', ci)
        self.assertIn('pull_request:', ci)
        self.assertIn('needs: [quality, test, python-minimum]', publish)
        self.assertNotIn('run: npm test', publish)
        self.assertIn('nightly|beta|theta)', publish)
        self.assertIn("steps.channel.outputs.kind == 'theta'", publish)
        self.assertIn('"${tag}" == "theta"', publish)
        self.assertNotIn("github.ref_name == 'theta'", publish)
        self.assertIn('main)', publish)
        self.assertIn('Unsupported publish ref', publish)
        self.assertIn('new="${base}-${kind}.${stamp}"', publish)
        self.assertIn('"${version}" "${tag}"', publish)
        self.assertIn('npm dist-tag add "${pkg}@${previous}" "${tag}"', publish)
        self.assertNotIn('npm dist-tag add "${pkg}@${previous}" nightly', publish)

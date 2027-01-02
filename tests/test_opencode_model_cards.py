"""Every public OpenCode chat card retains its capabilities and routing contract."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.provider_model_profile import apply_adapter_model_profiles
from ciel_runtime_support.providers.opencode import OpenCodeProviderAdapter
from ciel_runtime_support.providers.opencode_go import OpenCodeGoProviderAdapter
from ciel_runtime_support.providers.opencode_model_catalog import model_capabilities, project_metadata, reasoning_efforts, translated_protocol, vision_support


class OpenCodeModelCardTests(unittest.TestCase):
    def config(self, adapter, model, **options):
        return ProviderConfig(adapter.name, adapter.base_url, model, options=options)

    def test_all_chat_cards_project_capabilities_and_model_modalities(self):
        for adapter in (OpenCodeProviderAdapter(), OpenCodeGoProviderAdapter()):
            for model, card in adapter.documented_model_metadata().items():
                with self.subTest(provider=adapter.name, model=model):
                    projected = adapter.project_model_metadata(card)
                    self.assertIn('capabilities', projected)
                    self.assertEqual(card['capabilities'], projected['capabilities'])
                    self.assertEqual(card['modalities'], projected['modalities'])
                    config = self.config(adapter, model)
                    updates, _ = adapter.catalog_model_configuration(config, {})
                    self.assertEqual(vision_support(card), updates['supports_vision'])
                    caps = model_capabilities(card, adapter.select_protocol('anthropic_messages', config))
                    tiers = reasoning_efforts(caps)
                    if tiers:
                        self.assertEqual(tiers, updates['codex_model_catalog']['ciel_reasoning_efforts'])
                    legacy, _ = adapter.model_configuration_profile(config)
                    context, output = card.get('max_model_len'), card.get('max_output_tokens')
                    if context and output and 'max_output_tokens' not in legacy:
                        self.assertEqual(context, updates['context_window'])
                        self.assertEqual(min(output, 128000, context // 4), updates['max_output_tokens'])
                    self.assertNotIn('effort_level', updates)
                    self.assertTrue(adapter.project_router_model_metadata(config, model)['router_supported'])

    def test_generated_codex_card_uses_actual_model_efforts_and_image_input(self):
        from ciel_runtime_support.codex_model_catalog import CodexModelCatalogService, CodexModelCatalogSpec
        adapter = OpenCodeGoProviderAdapter()
        def run(*_args, **_kwargs):
            return SimpleNamespace(returncode=0, stdout=json.dumps({'models':[{'slug':'gpt-5.2','default_reasoning_level':'medium','supported_reasoning_levels':[{'effort':'medium'}],'input_modalities':['text']}]}))
        with tempfile.TemporaryDirectory() as root:
            service=CodexModelCatalogService(Path(root),run,lambda *_args:None)
            for model in ('minimax-m4','step-5','mimo-v2.6-pro','deepseek-v4-pro'):
                updates,_=adapter.catalog_model_configuration(self.config(adapter,model),{})
                spec=CodexModelCatalogSpec(alias='fixture-'+model,provider_label='OpenCode Go',context_window=1000000,model=model,metadata=updates['codex_model_catalog'])
                path=service.write('fixture-codex',spec,{})
                self.assertIsNotNone(path)
                card=json.loads(path.read_text(encoding='utf-8'))['models'][-1]
                if model=='minimax-m4':
                    self.assertEqual('max',card['default_reasoning_level'])
                    self.assertEqual(['low','medium','high','xhigh','max'],[r['effort'] for r in card['supported_reasoning_levels']])
                    self.assertIn('image',card['input_modalities'])
                elif model=='step-5':
                    # The 2026-12-15 card publishes its own effort list.
                    self.assertEqual(['low','medium','high','xhigh','max'],[r['effort'] for r in card['supported_reasoning_levels']])
                    self.assertIn(card['default_reasoning_level'],['low','medium','high','xhigh','max'])
                    self.assertIn('image',card['input_modalities'])
                elif model=='mimo-v2.6-pro':
                    # Reasoning without an effort list never inherits template tiers.
                    self.assertEqual([],card['supported_reasoning_levels'])
                    self.assertIsNone(card['default_reasoning_level'])
                else:
                    self.assertEqual(['text'],card['input_modalities'])

    def test_gemini_translation_is_official_origin_only_and_native_metadata_stays(self):
        for adapter, model in ((OpenCodeProviderAdapter(), 'gemini-4-neon'), (OpenCodeGoProviderAdapter(), 'gemini-4-argon')):
            config = self.config(adapter, model)
            self.assertEqual('anthropic_messages', adapter.select_protocol('openai_chat', config))
            metadata = adapter.project_router_model_metadata(config, model)
            self.assertEqual('interactions', metadata['opencode_native_api'])
            self.assertTrue(metadata['opencode_provider_translated'])
            self.assertIn('provider-translated', adapter.model_panel_badge(config, model))
            custom = ProviderConfig(adapter.name, 'https://custom.invalid/inference', model)
            self.assertEqual('google_generative', adapter.select_protocol('openai_chat', custom))
            forced = self.config(adapter, model, model_endpoints={model:'google-generative'})
            self.assertEqual('google_generative', adapter.select_protocol('anthropic_messages', forced))
            card = adapter.documented_model_metadata()[model]
            self.assertEqual('google_generative', translated_protocol(card, 'https://opencode.ai.evil.invalid'))

    def test_minimax_sampling_false_effort_default_and_explicit_output(self):
        adapter = OpenCodeGoProviderAdapter()
        config = self.config(adapter, 'minimax-m4', max_output_tokens=32000, output_tokens_explicit=True)
        updates, _ = adapter.catalog_model_configuration(config, {})
        self.assertEqual('max', updates['codex_model_catalog']['default_reasoning_level'])
        self.assertEqual(['low','medium','high','xhigh','max'], updates['codex_model_catalog']['ciel_reasoning_efforts'])
        self.assertNotIn('max_output_tokens', updates)
        request = {'model':'minimax-m4','temperature':0.7,'top_p':0.8,'top_k':20,'reasoning_effort':'minimal'}
        for protocol in ('openai_chat','anthropic_messages','openai_responses'):
            with self.subTest(protocol=protocol):
                normalized = adapter.normalize_request_options_for_protocol(config, request, protocol)
                self.assertFalse(set(('temperature','top_p','top_k')) & normalized.keys())
                self.assertEqual('low', normalized['reasoning_effort'])
        self.assertEqual(0.7, request['temperature'])
        self.assertFalse(adapter.option_presentation_policy(config).show_sampling_controls)

    def test_false_sampling_is_removed_before_strict_responses_projection(self):
        import ciel_runtime
        adapter=OpenCodeProviderAdapter()
        config=self.config(adapter,'gpt-6.2-sol')
        body={'model':'gpt-6.2-sol','max_tokens':32000,'messages':[{'role':'user','content':'hello'}], 'top_k':20,'temperature':0.5,'top_p':0.8}
        with self.assertRaisesRegex(ValueError,'top_k'):
            ciel_runtime.anthropic_messages_to_openai_responses(body,config.model,strict=True)
        cleaned=adapter.normalize_client_request_for_protocol(config,body,'openai_responses')
        request=ciel_runtime.anthropic_messages_to_openai_responses(cleaned,config.model,strict=True)
        self.assertEqual(32000,request['max_output_tokens'])
        self.assertFalse(set(('temperature','top_p','top_k')) & request.keys())
        self.assertIn('top_k',body)
        from ciel_runtime_support.providers.base import HttpBearerProviderAdapter
        generic=HttpBearerProviderAdapter(name='generic')
        self.assertEqual(body,generic.normalize_client_request_for_protocol(config,body,'openai_responses'))
        glm=self.config(OpenCodeGoProviderAdapter(),'glm-5.4')
        self.assertIn('top_k',OpenCodeGoProviderAdapter().normalize_client_request_for_protocol(glm,body|{'model':'glm-5.4'},'openai_responses'))

    def test_client_effort_survives_chat_conversion_and_default_is_not_injected(self):
        adapter = OpenCodeGoProviderAdapter()
        config = self.config(adapter, 'glm-5.4')
        self.assertEqual('low', adapter.openai_reasoning_effort(config, 'glm-5.4', {'output_config': {'effort': 'medium'}}))
        self.assertEqual('max', adapter.openai_reasoning_effort(config, 'glm-5.4', {'metadata': {'ciel_runtime_reasoning_effort': 'max'}}))
        minimax = self.config(adapter, 'minimax-m4')
        self.assertIsNone(adapter.openai_reasoning_effort(minimax, 'minimax-m4', {}))
        self.assertEqual('high', adapter.openai_reasoning_effort(self.config(adapter, 'minimax-m4', effort_level='high'), 'minimax-m4', {}))

    def test_glm_step_and_kimi_have_their_own_exact_tiers(self):
        adapter = OpenCodeGoProviderAdapter()
        for model, tiers in (('glm-5.4',['low','high','max']),('qwen4-max',['low','high','xhigh']),('step-5',['low','medium','high','xhigh','max']),('kimi-k3.1-pro',['low','high','max'])):
            config = self.config(adapter, model)
            caps = model_capabilities(adapter.model_card(config))
            self.assertEqual(tiers, reasoning_efforts(caps))
            self.assertTrue(vision_support(adapter.model_card(config)))
        step = adapter.normalize_request_options_for_protocol(self.config(adapter, 'step-5'), {'model':'step-5','temperature':0.7}, 'openai_chat')
        self.assertEqual(0.7, step['temperature'])
        updates, _ = adapter.catalog_model_configuration(self.config(adapter, 'step-5'), {})
        self.assertEqual(['low','medium','high','xhigh','max'], updates['codex_model_catalog']['ciel_reasoning_efforts'])
        self.assertNotIn('supported_reasoning_levels', updates['codex_model_catalog'])
        self.assertEqual(['effort','xhigh_effort','max_effort','thinking'], updates['claude_code_supported_capabilities'])
        # A published reasoning block without an effort list stays tierless.
        mimo, _ = adapter.catalog_model_configuration(self.config(adapter, 'mimo-v2.6-pro'), {})
        self.assertEqual([], mimo['codex_model_catalog']['supported_reasoning_levels'])
        self.assertIsNone(mimo['codex_model_catalog']['default_reasoning_level'])
        glm = adapter.normalize_request_options_for_protocol(self.config(adapter, 'glm-5.4'), {'model':'glm-5.4','tool_choice':'required'}, 'openai_chat')
        choices = model_capabilities(adapter.model_card(self.config(adapter,'glm-5.4')),'openai_chat').get('tools',{}).get('choice',[])
        if choices == ['auto']:
            self.assertEqual('auto',glm['tool_choice'])

    def test_api_specific_overrides_and_sampling_unknown_are_not_false(self):
        raw = {'capabilities':{'temperature':True,'tools':{'supported':True},'reasoning':{'supported':True}}, 'api':{'messages':{'base_url':'https://untrusted.invalid','capabilities':{'temperature':False,'tools':{'choice':['auto']}}},'chat-completions':{}}}
        projected = project_metadata(raw)
        self.assertNotIn('base_url', str(projected))
        self.assertFalse(model_capabilities(projected,'anthropic_messages')['temperature'])
        self.assertTrue(model_capabilities(projected,'openai_chat')['temperature'])
        self.assertTrue(model_capabilities(projected,'anthropic_messages')['tools']['supported'])
        self.assertIsNone(vision_support({}))

    def test_model_switch_clears_prior_capabilities_without_mutating_user_options(self):
        adapter = OpenCodeGoProviderAdapter()
        pcfg = {'current_model':'minimax-m4','max_output_tokens':32000,'output_tokens_explicit':True}
        def contract():
            return self.config(adapter, pcfg['current_model'], **pcfg)
        apply_adapter_model_profiles(adapter, contract, pcfg, lambda:{})
        self.assertTrue(pcfg['supports_vision'])
        pcfg['current_model']='deepseek-v4-pro'
        apply_adapter_model_profiles(adapter, contract, pcfg, lambda:{})
        self.assertFalse(pcfg['supports_vision'])
        self.assertEqual(['high','max'],pcfg['codex_model_catalog']['ciel_reasoning_efforts'])
        pcfg['current_model']='unknown-private-model'
        apply_adapter_model_profiles(adapter, contract, pcfg, lambda:{})
        self.assertNotIn('supports_vision',pcfg)
        self.assertNotIn('opencode_catalog_card',pcfg)
        self.assertEqual(32000,pcfg['max_output_tokens'])
        self.assertTrue(pcfg['output_tokens_explicit'])

    def test_live_card_overrides_snapshot_and_other_request_does_not_inherit_it(self):
        adapter = OpenCodeGoProviderAdapter()
        pcfg = {'current_model':'minimax-m4'}
        def contract(): return self.config(adapter,pcfg['current_model'],**pcfg)
        live = adapter.project_model_metadata({'type':'chat','capabilities':{'temperature':True},'modalities':{'input':['text']},'api':{'responses':{}},'recommended_api':'responses'})
        original = copy.deepcopy(live)
        apply_adapter_model_profiles(adapter,contract,pcfg,lambda:live)
        self.assertEqual(original,live)
        self.assertFalse(pcfg['supports_vision'])
        self.assertEqual('openai_responses',adapter.select_protocol('anthropic_messages',contract()))
        same=adapter.normalize_request_options_for_protocol(contract(),{'model':'minimax-m4','temperature':0.5},'openai_responses')
        self.assertEqual(0.5,same['temperature'])
        other=adapter.normalize_request_options_for_protocol(contract(),{'model':'glm-5.4','temperature':0.7},'openai_chat')
        self.assertEqual(0.7,other['temperature'])

    def test_false_tools_does_not_inject_gate_tools_or_silently_drop_client_tools(self):
        adapter=OpenCodeGoProviderAdapter()
        config=self.config(adapter,'fixture-no-tools',opencode_catalog_model='fixture-no-tools',opencode_catalog_card={'capabilities':{'tools':{'supported':False},'reasoning':{'supported':False}}})
        self.assertFalse(adapter.capabilities(config).supports_tools)
        body=adapter.normalize_request_options_for_protocol(config,{'model':'fixture-no-tools','reasoning_effort':'high'},'openai_chat')
        self.assertNotIn('tools',body)
        self.assertNotIn('reasoning_effort',body)
        with self.assertRaisesRegex(ValueError,'does not support tools'):
            adapter.normalize_request_options_for_protocol(config,{'model':'fixture-no-tools','tools':[{'name':'real_tool'}]},'openai_chat')


if __name__=='__main__':
    unittest.main()

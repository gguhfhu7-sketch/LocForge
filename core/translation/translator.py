"""Translator facade — one object that owns the full AI pipeline.

Combines: ProviderManager (key/config) + BatchProcessor (loop) +
TranslationManager (state). The UI layer only ever calls:

    translator.start(segments, callbacks...) / translator.cancel()

Keeping this orchestration out of the bridge makes it testable without Qt.
"""

from core.providers.provider_config import ProviderConfig
from core.providers.provider_manager import ProviderManager
from core.translation.prompt_builder import PromptBuilder
from core.utils.exceptions import ProviderError, ProviderNotConfiguredError
from core.utils.logger import get_logger

logger = get_logger("locforge.translator")


class Translator:

    def __init__(self, provider_manager: ProviderManager = None, config: ProviderConfig = None):
        self.config = config or ProviderConfig()
        self.provider_manager = provider_manager or ProviderManager(self.config)
        self.prompt_builder = PromptBuilder(self.config.system_prompt or None)

    def update_config(self, config: ProviderConfig):
        self.config = config.sanitize()
        self.provider_manager.update_config(self.config)
        self.prompt_builder.set_system_prompt(self.config.system_prompt or None)

    def get_system_prompt(self):
        return self.prompt_builder.system_prompt

    def test_connection(self) -> dict:
        try:
            provider = self.provider_manager.get_provider()
        except ProviderNotConfiguredError as error:
            return {"ok": False, "message": error.message_fa}
        return provider.test_connection(self.config.model)

    def list_models(self) -> dict:
        try:
            provider = self.provider_manager.get_provider()
            models = provider.list_models()
            return {"ok": True, "models": models}
        except ProviderError as error:
            return {"ok": False, "message": error.message_fa, "models": []}

    def run(self, segments, on_result, on_progress=None, on_log=None,
            on_batch_start=None, on_batch_done=None, cancel_check=None):
        """Blocking AI translation over *segments* (dict form).

        Designed to be executed inside a worker thread by the UI layer.
        Returns the BatchProcessor summary dict.
        """
        # Imported lazily: batch_processor imports back into this package.
        from core.batch.batch_processor import BatchProcessor

        processor = BatchProcessor(
            batch_size=self.config.batch_size,
            max_retries=self.config.max_retries,
            system_prompt=self.prompt_builder.system_prompt,
        )

        provider = self.provider_manager.get_provider()
        model = self.config.model
        system_prompt = self.prompt_builder.system_prompt

        def translate_fn(texts):
            return provider.translate(
                texts,
                system_prompt=system_prompt,
                model=model,
                cancel_check=cancel_check,
            )

        logger.info(
            f"AI translation starting: provider={provider.name}, model={model}, "
            f"batch_size={self.config.batch_size}, segments={len(segments)}"
        )

        return processor.run(
            segments,
            translate_fn=translate_fn,
            on_result=on_result,
            on_progress=on_progress,
            on_log=on_log,
            on_batch_start=on_batch_start,
            on_batch_done=on_batch_done,
            cancel_check=cancel_check,
        )

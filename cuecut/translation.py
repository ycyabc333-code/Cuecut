from collections.abc import Callable


TRANSLATION_TARGET = {"en": "zh", "zh": "en"}


def _find_model(models, source: str, target: str):
    return next((model for model in models if model.from_code == source and model.to_code == target), None)


def load_translator(source: str, target: str) -> Callable[[str], str]:
    try:
        from argostranslate import package, translate
    except ImportError as error:
        raise RuntimeError('翻译依赖不可用，请安装 pip install -e ".[subtitles,translation]"') from error

    try:
        model = _find_model(package.get_installed_packages(), source, target)
        if model is None:
            package.update_package_index()
            available = _find_model(package.get_available_packages(), source, target)
            if available is None:
                raise RuntimeError("模型索引中没有该语言方向")
            package.install_from_path(available.download())
            model = _find_model(package.get_installed_packages(), source, target)
            if model is None:
                raise RuntimeError("安装后未找到语言模型")

        source_language = translate.Language(source, model.from_name)
        target_language = translate.Language(target, model.to_name)
        return translate.PackageTranslation(source_language, target_language, model).translate
    except Exception as error:
        raise RuntimeError(f"无法准备 {source} → {target} 的本地翻译模型 {error}") from error

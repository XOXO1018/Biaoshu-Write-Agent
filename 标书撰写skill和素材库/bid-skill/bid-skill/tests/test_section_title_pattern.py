"""Verify _SECTION_TITLE_PATTERN logic distinguishes section titles from list items."""
import re

SECTION_TITLE_PATTERN = re.compile(
    r"^(十[二三四五六七八九]|[二三四五六七八九十百]+十[一二三四五六七八九]?|[一二三四五六七八九十百零]+|\d+)[、.]"
    r"|^（[一二三四五六七八九十\d]+）|^\([一二三四五六七八九十\d]+\)"
)
NUMERIC_DOT_PREFIX = re.compile(r"^\d+\.")
BODY_PUNCTUATION = re.compile(r"[，。；：！？]")


def is_section_title(text):
    if not text or not SECTION_TITLE_PATTERN.match(text) or len(text) >= 40:
        return False
    if NUMERIC_DOT_PREFIX.match(text) and BODY_PUNCTUATION.search(text):
        return False
    return True


def test_list_items_not_titles():
    """投标函中的编号列表项不应被识别为章节标题"""
    items = [
        "1.提供投标人须知规定的全部投标文件：加密版电子投标文件1份，备份投标文件1份。",
        "2.我方将按招标文件的规定履行全部责任和义务。",
        "3.我方已详细审查全部招标文件，我们完全理解并同意放弃对招标文件提出质疑或争议的权利。",
    ]
    for item in items:
        assert not is_section_title(item), f"Should not be title: {item}"


def test_numeric_dot_section_titles():
    """真正的数字+句点子章节标题应被识别"""
    titles = [
        "1.服务团队人员列表",
        "2.2024 年财务报告",
        "1.（示例）（管理体系认证 1 名称）",
        "1. 投标人机构信息",
    ]
    for title in titles:
        assert is_section_title(title), f"Should be title: {title}"


def test_chinese_number_titles():
    """中文数字章节标题应被识别"""
    titles = [
        "一、项目概述",
        "十三、资质证书",
        "二十一、其他",
    ]
    for title in titles:
        assert is_section_title(title), f"Should be title: {title}"


def test_arabic_dun_hao_titles():
    """阿拉伯数字+顿号章节标题应被识别"""
    titles = [
        "1、投标函",
        "2、法定代表人授权书",
    ]
    for title in titles:
        assert is_section_title(title), f"Should be title: {title}"


def test_parenthesized_titles():
    """括号编号标题应被识别"""
    titles = [
        "（一）项目背景",
        "(1)技术要求",
    ]
    for title in titles:
        assert is_section_title(title), f"Should be title: {title}"

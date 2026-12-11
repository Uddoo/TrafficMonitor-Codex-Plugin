#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <shellapi.h>

#include "PluginInterface.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <cwctype>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

namespace {

HMODULE g_module{};

constexpr int kDefaultRefreshIntervalSeconds = 60;
constexpr int kMinRefreshIntervalSeconds = 10;
constexpr int kMaxRefreshIntervalSeconds = 3600;
constexpr int kIntervalEditId = 1101;
constexpr int kOpenJsonButtonId = 1102;
constexpr int kOpenLogButtonId = 1103;
constexpr int kOpenScriptButtonId = 1104;
constexpr int kRefreshButtonId = 1105;
constexpr int kCopyJsonButtonId = 1106;
constexpr int kCopyLogButtonId = 1107;
constexpr int kCopyScriptButtonId = 1108;
constexpr int kLanguageComboId = 1109;
constexpr int kResetCreditsCheckboxId = 1110;
constexpr int kTokenUsageModeComboId = 1111;
constexpr int kQuotaBarHeight = 4;
constexpr int kQuotaBarWidth = 36;
constexpr int kQuotaValueGap = 3;

class CriticalSectionScope {
public:
    explicit CriticalSectionScope(CRITICAL_SECTION& section)
        : section_(section)
    {
        EnterCriticalSection(&section_);
    }

    ~CriticalSectionScope()
    {
        LeaveCriticalSection(&section_);
    }

    CriticalSectionScope(const CriticalSectionScope&) = delete;
    CriticalSectionScope& operator=(const CriticalSectionScope&) = delete;

private:
    CRITICAL_SECTION& section_;
};

enum class UiLanguage {
    Chinese,
    English,
};

enum class LanguageMode {
    Auto,
    Chinese,
    English,
};

enum class TokenUsageMode {
    Account,
    Local,
};

struct LocalizedText {
    const wchar_t* plugin_description;
    const wchar_t* tooltip_five_hour_quota;
    const wchar_t* tooltip_weekly_quota;
    const wchar_t* tooltip_reset;
    const wchar_t* tooltip_today_tokens;
    const wchar_t* tooltip_token_breakdown;
    const wchar_t* item_five_hour_name;
    const wchar_t* item_weekly_name;
    const wchar_t* item_five_hour_label;
    const wchar_t* item_weekly_label;
    const wchar_t* command_refresh;
    const wchar_t* command_open_json;
    const wchar_t* command_open_config_dir;
    const wchar_t* command_open_log;
    const wchar_t* notify_refreshed_prefix;
    const wchar_t* group_refresh_settings;
    const wchar_t* label_refresh_interval;
    const wchar_t* label_language;
    const wchar_t* label_token_usage_mode;
    const wchar_t* token_usage_account;
    const wchar_t* token_usage_local;
    const wchar_t* label_reset_credits;
    const wchar_t* language_auto;
    const wchar_t* language_chinese;
    const wchar_t* language_english;
    const wchar_t* unit_seconds;
    const wchar_t* refresh_range_hint;
    const wchar_t* group_file_locations;
    const wchar_t* label_status_json;
    const wchar_t* label_diagnostic_log;
    const wchar_t* label_collector_script;
    const wchar_t* button_open_json;
    const wchar_t* button_open_log;
    const wchar_t* button_open_script;
    const wchar_t* button_copy;
    const wchar_t* group_current_status;
    const wchar_t* label_status;
    const wchar_t* status_updated_at;
    const wchar_t* button_save_refresh;
    const wchar_t* button_refresh_now;
    const wchar_t* button_close;
    const wchar_t* notify_path_copied;
    const wchar_t* copy_failed_message;
    const wchar_t* not_found_prefix;
    const wchar_t* refresh_interval_validation_prefix;
    const wchar_t* refresh_interval_validation_suffix;
    const wchar_t* refresh_done_message;
    const wchar_t* options_title;
    const wchar_t* missing_collector_script_prefix;
    const wchar_t* reset_script_missing;
    const wchar_t* collecting_message;
    const wchar_t* reset_collecting;
    const wchar_t* log_start_collector;
    const wchar_t* log_collector_exit;
    const wchar_t* log_collector_timeout;
    const wchar_t* collector_running_notify;
    const wchar_t* log_collector_wait_failed;
    const wchar_t* powershell_launch_failed_prefix;
    const wchar_t* reset_launch_failed;
    const wchar_t* waiting_for_collection;
    const wchar_t* missing_script_or_status;
};

const LocalizedText& TextFor(UiLanguage language)
{
    static const LocalizedText zh{
        L"显示 Codex 5 小时和周剩余额度，提示框显示重置时间",
        L"5 小时剩余额度",
        L"周剩余额度",
        L"重置",
        L"今日 Token",
        L"Token 明细",
        L"Codex 5 小时额度",
        L"Codex 周额度",
        L"5h",
        L"周",
        L"立即刷新 Codex 用量",
        L"打开 Codex 用量 JSON",
        L"打开 Codex Usage 配置目录",
        L"打开 Codex Usage 诊断日志",
        L"Codex Usage 已刷新: ",
        L"刷新设置",
        L"刷新间隔",
        L"语言",
        L"Token 来源",
        L"账号今日用量",
        L"本地明细",
        L"查询 Codex 重置卡",
        L"自动",
        L"中文",
        L"English",
        L"秒",
        L"范围 10-3600，保存后立即刷新一次",
        L"文件位置",
        L"状态 JSON",
        L"诊断日志",
        L"采集脚本",
        L"打开 JSON",
        L"打开日志",
        L"打开脚本",
        L"复制",
        L"当前状态",
        L"状态",
        L"更新时间: ",
        L"保存并刷新",
        L"立即刷新",
        L"关闭",
        L"路径已复制到剪贴板",
        L"复制路径失败，请手动选中文本复制。",
        L"未找到",
        L"请输入 ",
        L" 之间的刷新间隔秒数。",
        L"Codex 用量已刷新。",
        L"Codex Usage 选项",
        L"未找到采集脚本: ",
        L"脚本缺失",
        L"正在生成 Codex 用量快照",
        L"采集中",
        L"启动采集: ",
        L"采集进程退出: ",
        L"采集进程仍在运行，已超过 15 秒等待窗口",
        L"Codex Usage 采集仍在运行，请稍后查看",
        L"等待采集进程失败: ",
        L"启动 PowerShell 采集失败: ",
        L"启动失败",
        L"正在生成 Codex 用量快照",
        L"未找到采集脚本或状态 JSON",
    };

    static const LocalizedText en{
        L"Displays remaining Codex 5-hour and weekly quota; tooltip shows reset time",
        L"5-hour quota remaining",
        L"Weekly quota remaining",
        L"Reset",
        L"Today's tokens",
        L"Token breakdown",
        L"Codex 5-hour quota",
        L"Codex weekly quota",
        L"5h",
        L"wk",
        L"Refresh Codex usage now",
        L"Open Codex usage JSON",
        L"Open Codex Usage config folder",
        L"Open Codex Usage diagnostic log",
        L"Codex Usage refreshed: ",
        L"Refresh settings",
        L"Refresh interval",
        L"Language",
        L"Token source",
        L"Account daily usage",
        L"Local input/output/cached",
        L"Fetch Codex reset credits",
        L"Auto",
        L"Chinese",
        L"English",
        L"sec",
        L"Range 10-3600. Saving refreshes once.",
        L"File locations",
        L"Status JSON",
        L"Diagnostic log",
        L"Collector script",
        L"Open JSON",
        L"Open log",
        L"Open script",
        L"Copy",
        L"Current status",
        L"Status",
        L"Updated: ",
        L"Save and refresh",
        L"Refresh now",
        L"Close",
        L"Path copied to clipboard",
        L"Could not copy the path. Select the text and copy it manually.",
        L"Not found: ",
        L"Enter a refresh interval between ",
        L" seconds.",
        L"Codex usage has been refreshed.",
        L"Codex Usage Options",
        L"Collector script not found: ",
        L"script missing",
        L"Generating Codex usage snapshot",
        L"collecting",
        L"Start collector: ",
        L"Collector process exited: ",
        L"Collector is still running after the 15-second wait window",
        L"Codex Usage collection is still running. Check again later.",
        L"Waiting for collector process failed: ",
        L"Failed to start PowerShell collector: ",
        L"launch failed",
        L"Generating Codex usage snapshot",
        L"Collector script or status JSON was not found",
    };

    return language == UiLanguage::English ? en : zh;
}

std::wstring LanguageModeToConfig(LanguageMode mode)
{
    switch (mode) {
    case LanguageMode::Chinese: return L"zh-CN";
    case LanguageMode::English: return L"en-US";
    case LanguageMode::Auto:
    default:
        return L"auto";
    }
}

LanguageMode LanguageModeFromConfig(const std::wstring& value)
{
    std::wstring lower = value;
    std::transform(lower.begin(), lower.end(), lower.begin(), [](wchar_t ch) {
        return static_cast<wchar_t>(std::towlower(ch));
    });

    if (lower == L"en" || lower == L"en-us" || lower == L"english")
        return LanguageMode::English;
    if (lower == L"zh" || lower == L"zh-cn" || lower == L"zh-hans" || lower == L"chinese")
        return LanguageMode::Chinese;
    return LanguageMode::Auto;
}

std::wstring TokenUsageModeToConfig(TokenUsageMode mode)
{
    return mode == TokenUsageMode::Local ? L"local" : L"account";
}

TokenUsageMode TokenUsageModeFromConfig(const std::wstring& value)
{
    std::wstring lower = value;
    std::transform(lower.begin(), lower.end(), lower.begin(), [](wchar_t ch) {
        return static_cast<wchar_t>(std::towlower(ch));
    });

    if (lower == L"local" || lower == L"rollout" || lower == L"split" || lower == L"breakdown")
        return TokenUsageMode::Local;
    return TokenUsageMode::Account;
}

UiLanguage LanguageFromLangId(unsigned short language_id)
{
    return PRIMARYLANGID(language_id) == LANG_CHINESE ? UiLanguage::Chinese : UiLanguage::English;
}

const wchar_t* LanguageArgument(UiLanguage language)
{
    return language == UiLanguage::English ? L"en-US" : L"zh-CN";
}

const wchar_t* TokenUsageModeArgument(TokenUsageMode mode)
{
    return mode == TokenUsageMode::Local ? L"local" : L"account";
}

int LanguageModeToComboIndex(LanguageMode mode)
{
    switch (mode) {
    case LanguageMode::Chinese: return 1;
    case LanguageMode::English: return 2;
    case LanguageMode::Auto:
    default:
        return 0;
    }
}

LanguageMode LanguageModeFromComboIndex(int index)
{
    if (index == 1)
        return LanguageMode::Chinese;
    if (index == 2)
        return LanguageMode::English;
    return LanguageMode::Auto;
}

int TokenUsageModeToComboIndex(TokenUsageMode mode)
{
    return mode == TokenUsageMode::Local ? 1 : 0;
}

TokenUsageMode TokenUsageModeFromComboIndex(int index)
{
    return index == 1 ? TokenUsageMode::Local : TokenUsageMode::Account;
}

std::wstring Utf8ToWide(const std::string& value)
{
    if (value.empty())
        return {};
    int required = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (required <= 0)
        return {};
    std::wstring result(required, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), required);
    return result;
}

std::string WideToUtf8(const std::wstring& value)
{
    if (value.empty())
        return {};
    int required = WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (required <= 0)
        return {};
    std::string result(required, '\0');
    WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), required, nullptr, nullptr);
    return result;
}

std::wstring GetEnvironmentString(const wchar_t* name)
{
    DWORD required = GetEnvironmentVariableW(name, nullptr, 0);
    if (required == 0)
        return {};
    std::wstring value(required, L'\0');
    DWORD written = GetEnvironmentVariableW(name, value.data(), required);
    if (written == 0)
        return {};
    value.resize(written);
    return value;
}

bool FileExists(const std::wstring& path)
{
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool DirectoryExists(const std::wstring& path)
{
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

std::wstring DirectoryName(const std::wstring& path)
{
    size_t pos = path.find_last_of(L"\\/");
    if (pos == std::wstring::npos)
        return {};
    return path.substr(0, pos);
}

std::wstring JoinPath(const std::wstring& left, const std::wstring& right)
{
    if (left.empty())
        return right;
    wchar_t last = left.back();
    if (last == L'\\' || last == L'/')
        return left + right;
    return left + L"\\" + right;
}

bool EnsureDirectory(const std::wstring& path)
{
    if (path.empty() || DirectoryExists(path))
        return true;

    std::wstring normalized = path;
    for (wchar_t& ch : normalized) {
        if (ch == L'/')
            ch = L'\\';
    }

    size_t start = 0;
    if (normalized.size() >= 3 && normalized[1] == L':' && normalized[2] == L'\\')
        start = 3;

    for (size_t pos = normalized.find(L'\\', start); pos != std::wstring::npos; pos = normalized.find(L'\\', pos + 1)) {
        std::wstring part = normalized.substr(0, pos);
        if (!part.empty() && !DirectoryExists(part))
            CreateDirectoryW(part.c_str(), nullptr);
    }

    return DirectoryExists(normalized) || CreateDirectoryW(normalized.c_str(), nullptr) != FALSE || GetLastError() == ERROR_ALREADY_EXISTS;
}

std::wstring GetModuleDirectory()
{
    std::wstring buffer(MAX_PATH, L'\0');
    DWORD size = GetModuleFileNameW(g_module, buffer.data(), static_cast<DWORD>(buffer.size()));
    while (size == buffer.size()) {
        buffer.resize(buffer.size() * 2);
        size = GetModuleFileNameW(g_module, buffer.data(), static_cast<DWORD>(buffer.size()));
    }
    if (size == 0)
        return {};
    buffer.resize(size);
    return DirectoryName(buffer);
}

std::optional<std::string> ReadFileUtf8(const std::wstring& path)
{
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return std::nullopt;

    LARGE_INTEGER size{};
    if (!GetFileSizeEx(file, &size) || size.QuadPart < 0 || size.QuadPart > 4 * 1024 * 1024) {
        CloseHandle(file);
        return std::nullopt;
    }

    std::string data(static_cast<size_t>(size.QuadPart), '\0');
    DWORD read{};
    BOOL ok = data.empty() || ReadFile(file, data.data(), static_cast<DWORD>(data.size()), &read, nullptr);
    CloseHandle(file);
    if (!ok)
        return std::nullopt;
    data.resize(read);
    if (data.size() >= 3 && static_cast<unsigned char>(data[0]) == 0xEF && static_cast<unsigned char>(data[1]) == 0xBB && static_cast<unsigned char>(data[2]) == 0xBF)
        data.erase(0, 3);
    return data;
}

std::wstring QuoteArg(const std::wstring& arg)
{
    std::wstring quoted = L"\"";
    for (wchar_t ch : arg) {
        if (ch == L'"')
            quoted += L"\\\"";
        else
            quoted += ch;
    }
    quoted += L"\"";
    return quoted;
}

std::wstring FormatLastError(DWORD error)
{
    if (error == 0)
        return L"0";

    wchar_t* buffer{};
    DWORD size = FormatMessageW(
        FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr,
        error,
        MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT),
        reinterpret_cast<LPWSTR>(&buffer),
        0,
        nullptr);

    std::wstring message = std::to_wstring(error);
    if (size != 0 && buffer != nullptr) {
        message += L" ";
        message += buffer;
        while (!message.empty() && (message.back() == L'\r' || message.back() == L'\n' || message.back() == L' '))
            message.pop_back();
    }
    if (buffer != nullptr)
        LocalFree(buffer);
    return message;
}

std::wstring NowLocalText()
{
    SYSTEMTIME time{};
    GetLocalTime(&time);
    wchar_t buffer[32]{};
    swprintf_s(buffer, L"%04u-%02u-%02u %02u:%02u:%02u", time.wYear, time.wMonth, time.wDay, time.wHour, time.wMinute, time.wSecond);
    return buffer;
}

std::string JsonEscapeUtf8(const std::wstring& value)
{
    std::string input = WideToUtf8(value);
    std::string output;
    output.reserve(input.size() + 16);
    for (unsigned char ch : input) {
        switch (ch) {
        case '\\': output += "\\\\"; break;
        case '"': output += "\\\""; break;
        case '\b': output += "\\b"; break;
        case '\f': output += "\\f"; break;
        case '\n': output += "\\n"; break;
        case '\r': output += "\\r"; break;
        case '\t': output += "\\t"; break;
        default:
            if (ch < 0x20) {
                char escaped[8]{};
                sprintf_s(escaped, "\\u%04x", ch);
                output += escaped;
            } else {
                output.push_back(static_cast<char>(ch));
            }
            break;
        }
    }
    return output;
}

bool WriteUtf8File(const std::wstring& path, const std::string& content)
{
    EnsureDirectory(DirectoryName(path));
    HANDLE file = CreateFileW(path.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return false;
    DWORD written{};
    BOOL ok = content.empty() || WriteFile(file, content.data(), static_cast<DWORD>(content.size()), &written, nullptr);
    CloseHandle(file);
    return ok != FALSE;
}

void AppendUtf8File(const std::wstring& path, const std::string& content)
{
    EnsureDirectory(DirectoryName(path));
    HANDLE file = CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return;
    DWORD written{};
    if (!content.empty())
        WriteFile(file, content.data(), static_cast<DWORD>(content.size()), &written, nullptr);
    CloseHandle(file);
}

bool IsJsonWhitespace(char ch)
{
    return ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n';
}

size_t SkipJsonWhitespace(const std::string& json, size_t pos)
{
    while (pos < json.size() && IsJsonWhitespace(json[pos]))
        ++pos;
    return pos;
}

int HexDigitValue(char ch)
{
    if (ch >= '0' && ch <= '9')
        return ch - '0';
    if (ch >= 'a' && ch <= 'f')
        return 10 + ch - 'a';
    if (ch >= 'A' && ch <= 'F')
        return 10 + ch - 'A';
    return -1;
}

std::optional<unsigned int> ParseJsonUnicodeEscape(const std::string& json, size_t pos)
{
    if (pos + 4 > json.size())
        return std::nullopt;
    unsigned int value = 0;
    for (size_t index = 0; index < 4; ++index) {
        int digit = HexDigitValue(json[pos + index]);
        if (digit < 0)
            return std::nullopt;
        value = (value << 4) | static_cast<unsigned int>(digit);
    }
    return value;
}

void AppendUtf8CodePoint(std::string& output, unsigned int code_point)
{
    if (code_point <= 0x7F) {
        output.push_back(static_cast<char>(code_point));
    } else if (code_point <= 0x7FF) {
        output.push_back(static_cast<char>(0xC0 | (code_point >> 6)));
        output.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    } else if (code_point <= 0xFFFF) {
        output.push_back(static_cast<char>(0xE0 | (code_point >> 12)));
        output.push_back(static_cast<char>(0x80 | ((code_point >> 6) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    } else if (code_point <= 0x10FFFF) {
        output.push_back(static_cast<char>(0xF0 | (code_point >> 18)));
        output.push_back(static_cast<char>(0x80 | ((code_point >> 12) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | ((code_point >> 6) & 0x3F)));
        output.push_back(static_cast<char>(0x80 | (code_point & 0x3F)));
    }
}

std::optional<std::wstring> DecodeJsonStringLiteral(const std::string& json, size_t quote_pos, size_t* end_pos = nullptr)
{
    if (quote_pos >= json.size() || json[quote_pos] != '"')
        return std::nullopt;

    std::string utf8;
    for (size_t pos = quote_pos + 1; pos < json.size(); ++pos) {
        char ch = json[pos];
        if (ch == '"') {
            if (end_pos != nullptr)
                *end_pos = pos + 1;
            return Utf8ToWide(utf8);
        }
        if (ch != '\\') {
            utf8.push_back(ch);
            continue;
        }

        if (++pos >= json.size())
            return std::nullopt;
        char escaped = json[pos];
        switch (escaped) {
        case '"': utf8.push_back('"'); break;
        case '\\': utf8.push_back('\\'); break;
        case '/': utf8.push_back('/'); break;
        case 'b': utf8.push_back('\b'); break;
        case 'f': utf8.push_back('\f'); break;
        case 'n': utf8.push_back('\n'); break;
        case 'r': utf8.push_back('\r'); break;
        case 't': utf8.push_back('\t'); break;
        case 'u': {
            auto high = ParseJsonUnicodeEscape(json, pos + 1);
            if (!high)
                return std::nullopt;
            pos += 4;
            unsigned int code_point = *high;
            if (code_point >= 0xD800 && code_point <= 0xDBFF) {
                if (pos + 6 >= json.size() || json[pos + 1] != '\\' || json[pos + 2] != 'u')
                    return std::nullopt;
                auto low = ParseJsonUnicodeEscape(json, pos + 3);
                if (!low || *low < 0xDC00 || *low > 0xDFFF)
                    return std::nullopt;
                code_point = 0x10000 + ((code_point - 0xD800) << 10) + (*low - 0xDC00);
                pos += 6;
            } else if (code_point >= 0xDC00 && code_point <= 0xDFFF) {
                return std::nullopt;
            }
            AppendUtf8CodePoint(utf8, code_point);
            break;
        }
        default:
            return std::nullopt;
        }
    }
    return std::nullopt;
}

std::optional<size_t> SkipJsonValue(const std::string& json, size_t pos)
{
    pos = SkipJsonWhitespace(json, pos);
    if (pos >= json.size())
        return std::nullopt;

    bool in_string = false;
    bool escaped = false;
    int depth = 0;
    for (size_t index = pos; index < json.size(); ++index) {
        char ch = json[index];
        if (in_string) {
            if (escaped)
                escaped = false;
            else if (ch == '\\')
                escaped = true;
            else if (ch == '"')
                in_string = false;
            continue;
        }
        if (ch == '"') {
            in_string = true;
            continue;
        }
        if (ch == '{' || ch == '[') {
            ++depth;
            continue;
        }
        if (ch == '}' || ch == ']') {
            if (depth == 0)
                return index;
            --depth;
            continue;
        }
        if (ch == ',' && depth == 0)
            return index;
    }
    return json.size();
}

std::optional<size_t> FindTopLevelJsonValueStart(const std::string& json, const std::string& key)
{
    size_t pos = SkipJsonWhitespace(json, 0);
    if (pos >= json.size() || json[pos] != '{')
        return std::nullopt;
    ++pos;

    while (pos < json.size()) {
        pos = SkipJsonWhitespace(json, pos);
        if (pos < json.size() && json[pos] == '}')
            return std::nullopt;
        size_t after_key = 0;
        auto parsed_key = DecodeJsonStringLiteral(json, pos, &after_key);
        if (!parsed_key)
            return std::nullopt;
        pos = SkipJsonWhitespace(json, after_key);
        if (pos >= json.size() || json[pos] != ':')
            return std::nullopt;
        pos = SkipJsonWhitespace(json, pos + 1);
        if (WideToUtf8(*parsed_key) == key)
            return pos;

        auto value_end = SkipJsonValue(json, pos);
        if (!value_end)
            return std::nullopt;
        pos = SkipJsonWhitespace(json, *value_end);
        if (pos < json.size() && json[pos] == ',') {
            ++pos;
            continue;
        }
        if (pos < json.size() && json[pos] == '}')
            return std::nullopt;
        return std::nullopt;
    }
    return std::nullopt;
}

std::wstring ExtractJsonString(const std::string& json, const std::string& key, const std::wstring& fallback = L"")
{
    auto start = FindTopLevelJsonValueStart(json, key);
    if (!start || json[*start] != '"')
        return fallback;
    auto decoded = DecodeJsonStringLiteral(json, *start);
    return decoded ? *decoded : fallback;
}

std::optional<double> ExtractJsonNumber(const std::string& json, const std::string& key)
{
    auto start = FindTopLevelJsonValueStart(json, key);
    if (!start)
        return std::nullopt;
    char* end{};
    double value = std::strtod(json.c_str() + *start, &end);
    if (end == json.c_str() + *start || !std::isfinite(value))
        return std::nullopt;
    while (*end == ' ' || *end == '\t' || *end == '\r' || *end == '\n')
        ++end;
    if (*end != ',' && *end != '}' && *end != ']')
        return std::nullopt;
    return value;
}

std::wstring FormatTooltipLine(const wchar_t* label, const std::wstring& value)
{
    std::wstring line(label);
    line += L": ";
    line += value.empty() ? L"--" : value;
    line += L"\r\n";
    return line;
}

std::optional<int> ParseRefreshIntervalSeconds(const std::wstring& text)
{
    const wchar_t* begin = text.c_str();
    while (*begin != L'\0' && iswspace(*begin))
        ++begin;

    wchar_t* end{};
    long value = wcstol(begin, &end, 10);
    if (end == begin)
        return std::nullopt;

    while (*end != L'\0' && iswspace(*end))
        ++end;
    if (*end != L'\0')
        return std::nullopt;
    if (value < kMinRefreshIntervalSeconds || value > kMaxRefreshIntervalSeconds)
        return std::nullopt;
    return static_cast<int>(value);
}

void ApplyDefaultFont(HWND hwnd)
{
    SendMessageW(hwnd, WM_SETFONT, reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)), TRUE);
}

int ScaleForDpi(int value, int dpi)
{
    if (dpi <= 0)
        dpi = 96;
    return MulDiv(value, dpi, 96);
}

HWND CreateChildControl(
    HWND parent,
    const wchar_t* class_name,
    const std::wstring& text,
    DWORD style,
    DWORD ex_style,
    int id,
    int x,
    int y,
    int width,
    int height)
{
    HWND control = CreateWindowExW(
        ex_style,
        class_name,
        text.c_str(),
        WS_CHILD | WS_VISIBLE | style,
        x,
        y,
        width,
        height,
        parent,
        reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),
        g_module,
        nullptr);
    if (control != nullptr)
        ApplyDefaultFont(control);
    return control;
}

bool CopyTextToClipboard(HWND owner, const std::wstring& text)
{
    if (!OpenClipboard(owner))
        return false;

    EmptyClipboard();
    const size_t byte_count = (text.size() + 1) * sizeof(wchar_t);
    HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, byte_count);
    if (memory == nullptr) {
        CloseClipboard();
        return false;
    }

    void* buffer = GlobalLock(memory);
    if (buffer == nullptr) {
        GlobalFree(memory);
        CloseClipboard();
        return false;
    }

    std::memcpy(buffer, text.c_str(), byte_count);
    GlobalUnlock(memory);

    if (SetClipboardData(CF_UNICODETEXT, memory) == nullptr) {
        GlobalFree(memory);
        CloseClipboard();
        return false;
    }

    CloseClipboard();
    return true;
}

void CenterWindowOnParent(HWND window, HWND parent)
{
    RECT window_rect{};
    GetWindowRect(window, &window_rect);
    int width = window_rect.right - window_rect.left;
    int height = window_rect.bottom - window_rect.top;

    RECT target{};
    if (parent != nullptr && IsWindow(parent))
        GetWindowRect(parent, &target);
    else
        SystemParametersInfoW(SPI_GETWORKAREA, 0, &target, 0);

    int x = target.left + ((target.right - target.left) - width) / 2;
    int y = target.top + ((target.bottom - target.top) - height) / 2;
    SetWindowPos(window, nullptr, x, y, 0, 0, SWP_NOZORDER | SWP_NOSIZE);
}

struct DrawColors {
    COLORREF accent{};
    COLORREF track{};
    COLORREF border{};
    COLORREF text{};
    COLORREF muted{};
};

float ClampRatio(float value)
{
    return std::clamp(value, 0.0f, 1.0f);
}

COLORREF MixColor(COLORREF low, COLORREF high, float ratio)
{
    ratio = ClampRatio(ratio);
    auto mix_channel = [ratio](int a, int b) {
        return static_cast<int>(std::lround(a + ((b - a) * ratio)));
    };
    return RGB(
        mix_channel(GetRValue(low), GetRValue(high)),
        mix_channel(GetGValue(low), GetGValue(high)),
        mix_channel(GetBValue(low), GetBValue(high)));
}

COLORREF RemainingQuotaColor(float remaining_ratio, bool dark_mode)
{
    return dark_mode
        ? MixColor(RGB(232, 92, 82), RGB(56, 196, 122), remaining_ratio)
        : MixColor(RGB(212, 54, 48), RGB(34, 154, 86), remaining_ratio);
}

DrawColors GetQuotaDrawColors(float remaining_ratio, bool dark_mode, bool available)
{
    if (!available) {
        return dark_mode
            ? DrawColors{ RGB(92, 98, 108), RGB(42, 45, 50), RGB(70, 76, 84), RGB(212, 218, 226), RGB(132, 140, 150) }
            : DrawColors{ RGB(150, 156, 164), RGB(232, 236, 240), RGB(188, 194, 202), RGB(48, 54, 60), RGB(128, 136, 146) };
    }

    return dark_mode
        ? DrawColors{ RemainingQuotaColor(remaining_ratio, true), RGB(42, 48, 50), RGB(76, 86, 88), RGB(228, 234, 238), RGB(132, 140, 150) }
        : DrawColors{ RemainingQuotaColor(remaining_ratio, false), RGB(232, 236, 240), RGB(184, 192, 198), RGB(45, 52, 58), RGB(128, 136, 146) };
}

int MeasureTextWidth(HDC dc, const wchar_t* text)
{
    if (dc == nullptr || text == nullptr || *text == L'\0')
        return 0;

    SIZE size{};
    if (!GetTextExtentPoint32W(dc, text, static_cast<int>(wcslen(text)), &size))
        return 0;
    return size.cx;
}

int QuotaLabelSlotWidth(HDC dc)
{
    return std::max(std::max(MeasureTextWidth(dc, L"5h"), MeasureTextWidth(dc, L"周")), MeasureTextWidth(dc, L"wk"));
}

int QuotaPercentSlotWidth(HDC dc)
{
    return MeasureTextWidth(dc, L"100%");
}

void FillSolidRect(HDC dc, const RECT& rect, COLORREF color)
{
    if (dc == nullptr || rect.right <= rect.left || rect.bottom <= rect.top)
        return;

    HBRUSH brush = CreateSolidBrush(color);
    if (brush == nullptr)
        return;
    FillRect(dc, &rect, brush);
    DeleteObject(brush);
}

void FrameSolidRect(HDC dc, const RECT& rect, COLORREF color)
{
    if (dc == nullptr || rect.right <= rect.left || rect.bottom <= rect.top)
        return;

    HBRUSH brush = CreateSolidBrush(color);
    if (brush == nullptr)
        return;
    FrameRect(dc, &rect, brush);
    DeleteObject(brush);
}

void DrawQuotaBar(
    HDC dc,
    const wchar_t* label_text,
    const wchar_t* value_text,
    const wchar_t* value_sample_text,
    float remaining_ratio,
    int x,
    int y,
    int w,
    int h,
    bool dark_mode)
{
    if (dc == nullptr || label_text == nullptr || value_text == nullptr || value_sample_text == nullptr || w <= 0 || h <= 0)
        return;

    const bool available = value_text[0] != L'-';
    const float ratio = available ? ClampRatio(remaining_ratio) : 0.0f;
    const DrawColors colors = GetQuotaDrawColors(ratio, dark_mode, available);
    const int padding = 4;
    const int gap = 6;
    const int accent_width = 3;
    const int bar_height = kQuotaBarHeight;

    const int label_slot_width = QuotaLabelSlotWidth(dc);
    const int value_width = std::max(MeasureTextWidth(dc, value_text), QuotaPercentSlotWidth(dc));

    RECT rect{ x, y, x + w, y + h };
    RECT accent_rect{ rect.left + padding, rect.top + 2, rect.left + padding + accent_width, rect.bottom - 2 };
    FillSolidRect(dc, accent_rect, colors.accent);

    const int content_left = accent_rect.right + gap;
    const int bar_left = content_left + label_slot_width + gap;
    const int bar_right = bar_left + kQuotaBarWidth;

    const int center_y = rect.top + (h / 2);
    const int bar_top = center_y - (bar_height / 2);
    RECT bar_rect{ bar_left, bar_top, bar_right, bar_top + bar_height };
    RECT fill_rect = bar_rect;
    fill_rect.right = fill_rect.left + static_cast<int>(std::lround((fill_rect.right - fill_rect.left) * ratio));

    FillSolidRect(dc, bar_rect, colors.track);
    FillSolidRect(dc, fill_rect, colors.accent);
    FrameSolidRect(dc, bar_rect, colors.border);

    int old_bk_mode = SetBkMode(dc, TRANSPARENT);
    COLORREF old_text_color = GetTextColor(dc);

    RECT label_rect{ content_left, rect.top, std::max(content_left, bar_left - gap), rect.bottom };
    RECT value_rect{ bar_right + kQuotaValueGap, rect.top, bar_right + kQuotaValueGap + value_width, rect.bottom };

    SetTextColor(dc, colors.text);
    DrawTextW(dc, label_text, -1, &label_rect, DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX | DT_END_ELLIPSIS);

    SetTextColor(dc, available ? colors.text : colors.muted);
    DrawTextW(dc, value_text, -1, &value_rect, DT_RIGHT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX | DT_END_ELLIPSIS);

    SetTextColor(dc, old_text_color);
    SetBkMode(dc, old_bk_mode);
}

std::optional<double> RemainingPercentFromJson(const std::string& json, const std::string& remaining_key, const std::string& used_key)
{
    if (auto value = ExtractJsonNumber(json, remaining_key))
        return std::clamp(*value, 0.0, 100.0);
    if (auto used = ExtractJsonNumber(json, used_key))
        return std::clamp(100.0 - *used, 0.0, 100.0);
    return std::nullopt;
}

enum class ItemKind {
    FiveHour,
    Weekly,
};

struct UsageSnapshot {
    std::wstring five_hour_display = L"--";
    std::wstring weekly_display = L"--";
    std::wstring collection_diagnostics_tooltip;
    std::wstring reset_display = L"--";
    std::wstring status = L"waiting";
    std::wstring message;
    std::wstring generated_at_local = L"--";
    std::wstring plan_type = L"--";
    std::wstring rate_source = L"--";
    std::wstring today_tokens_display = L"--";
    std::wstring today_token_mode = L"account";
    std::wstring today_input_tokens_display = L"--";
    std::wstring today_output_tokens_display = L"--";
    std::wstring today_cached_input_tokens_display = L"--";
    std::wstring today_model_usage_tooltip;
    std::wstring reset_credits_tooltip;
    float five_hour_graph = 0.0f;
    float weekly_graph = 0.0f;
    std::wstring tooltip;
};

std::wstring BuildTooltip(const UsageSnapshot& snapshot, UiLanguage language)
{
    const LocalizedText& text = TextFor(language);
    std::wstring tooltip =
        FormatTooltipLine(text.tooltip_five_hour_quota, snapshot.five_hour_display) +
        FormatTooltipLine(text.tooltip_weekly_quota, snapshot.weekly_display) +
        FormatTooltipLine(text.tooltip_reset, snapshot.reset_display);
    if (!snapshot.collection_diagnostics_tooltip.empty()) {
        tooltip += L"\r\n" + snapshot.collection_diagnostics_tooltip + L"\r\n";
    }
    tooltip +=
        L"\r\n";
    if (TokenUsageModeFromConfig(snapshot.today_token_mode) == TokenUsageMode::Local) {
        tooltip +=
            std::wstring(text.tooltip_token_breakdown) + L"\r\n" +
            FormatTooltipLine(L"Input", snapshot.today_input_tokens_display) +
            FormatTooltipLine(L"Output", snapshot.today_output_tokens_display) +
            FormatTooltipLine(L"Cached", snapshot.today_cached_input_tokens_display);
    } else {
        tooltip += FormatTooltipLine(text.tooltip_today_tokens, snapshot.today_tokens_display);
    }
    if (!snapshot.today_model_usage_tooltip.empty()) {
        tooltip += L"\r\n";
        tooltip += snapshot.today_model_usage_tooltip;
    }
    if (!snapshot.reset_credits_tooltip.empty()) {
        tooltip += L"\r\n";
        tooltip += snapshot.reset_credits_tooltip;
    }
    return tooltip;
}

class CodexUsagePlugin;

class CodexUsageItem final : public IPluginItem {
public:
    CodexUsageItem(CodexUsagePlugin& plugin, ItemKind kind, const wchar_t* name, const wchar_t* id, const wchar_t* label, const wchar_t* sample)
        : plugin_(plugin), kind_(kind), name_(name), id_(id), label_(label), sample_(sample)
    {
    }

    const wchar_t* GetItemName() const override { return name_.c_str(); }
    const wchar_t* GetItemId() const override { return id_.c_str(); }
    const wchar_t* GetItemLableText() const override { return label_.c_str(); }
    const wchar_t* GetItemValueText() const override;
    const wchar_t* GetItemValueSampleText() const override { return sample_.c_str(); }
    bool IsCustomDraw() const override;
    int GetItemWidth() const override;
    int GetItemWidthEx(void* hDC) const override;
    void DrawItem(void* hDC, int x, int y, int w, int h, bool dark_mode) override;
    int IsDrawResourceUsageGraph() const override;
    float GetResourceUsageGraphValue() const override;
    int OnMouseEvent(MouseEventType type, int, int, void*, int) override;
    void SetLocalizedText(const wchar_t* name, const wchar_t* label)
    {
        name_ = name;
        label_ = label;
    }

private:
    CodexUsagePlugin& plugin_;
    ItemKind kind_;
    std::wstring name_;
    std::wstring id_;
    std::wstring label_;
    std::wstring sample_;
};

class CodexUsagePlugin final : public ITMPlugin {
public:
    static CodexUsagePlugin& Instance()
    {
        static CodexUsagePlugin instance;
        return instance;
    }

    IPluginItem* GetItem(int index) override
    {
        if (index < 0 || index >= static_cast<int>(items_.size()))
            return nullptr;
        return &items_[static_cast<size_t>(index)];
    }

    void DataRequired() override
    {
        LaunchCollector(false, false);
        LoadSnapshot();
    }

    const wchar_t* GetInfo(PluginInfoIndex index) override
    {
        switch (index) {
        case TMI_NAME: return L"Codex Usage";
        case TMI_DESCRIPTION: return Text().plugin_description;
        case TMI_AUTHOR: return L"Codex";
        case TMI_COPYRIGHT: return L"MIT; PluginInterface.h Copyright (C) by Zhong Yang";
        case TMI_VERSION: return L"0.1.14";
        case TMI_URL: return L"https://github.com/zhongyang219/TrafficMonitor/wiki/%E6%8F%92%E4%BB%B6%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97";
        default: return L"";
        }
    }

    const wchar_t* GetTooltipInfo() override
    {
        return snapshot_.tooltip.c_str();
    }

    void OnExtenedInfo(ExtendedInfoIndex index, const wchar_t* data) override
    {
        if (index == EI_CONFIG_DIR && data != nullptr && data[0] != L'\0') {
            config_dir_ = data;
            status_path_.clear();
            settings_loaded_ = false;
            LoadSettings();
        }
    }

    void OnInitialize(ITrafficMonitor* pApp) override
    {
        app_ = pApp;
        LoadSettings();
        UpdateItemTexts();
        LaunchCollector(false, false);
        LoadSnapshot();
    }

    OptionReturn ShowOptionsDialog(void* hParent) override
    {
        return RunOptionsDialog(static_cast<HWND>(hParent));
    }

    int GetCommandCount() override { return 4; }

    const wchar_t* GetCommandName(int command_index) override
    {
        const LocalizedText& text = Text();
        switch (command_index) {
        case 0: return text.command_refresh;
        case 1: return text.command_open_json;
        case 2: return text.command_open_config_dir;
        case 3: return text.command_open_log;
        default: return nullptr;
        }
    }

    void OnPluginCommand(int command_index, void* hWnd, void*) override
    {
        HWND parent = static_cast<HWND>(hWnd);
        if (command_index == 0) {
            LaunchCollector(true, true);
            LoadSnapshot();
            Notify(std::wstring(Text().notify_refreshed_prefix) + snapshot_.five_hour_display + L" / " + snapshot_.weekly_display);
        } else if (command_index == 1) {
            OpenTextFile(StatusPath());
        } else if (command_index == 2) {
            EnsureDirectory(DirectoryName(StatusPath()));
            ShellExecuteW(parent, L"open", DirectoryName(StatusPath()).c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        } else if (command_index == 3) {
            OpenTextFile(LogPath());
        }
    }

    const wchar_t* ItemText(ItemKind kind) const
    {
        switch (kind) {
        case ItemKind::FiveHour: return snapshot_.five_hour_display.c_str();
        case ItemKind::Weekly: return snapshot_.weekly_display.c_str();
        default: return L"--";
        }
    }

    float GraphValue(ItemKind kind) const
    {
        switch (kind) {
        case ItemKind::FiveHour: return snapshot_.five_hour_graph;
        case ItemKind::Weekly: return snapshot_.weekly_graph;
        default: return 0.0f;
        }
    }

    void RefreshNow()
    {
        LaunchCollector(true, true);
        LoadSnapshot();
    }

private:
    CodexUsagePlugin()
        : items_{
            CodexUsageItem(*this, ItemKind::FiveHour, L"Codex 5 小时额度", L"CodexFiveHourQuota", L"5h", L"100%"),
            CodexUsageItem(*this, ItemKind::Weekly, L"Codex 周额度", L"CodexWeeklyQuota", L"周", L"100%")
        }
    {
        InitializeCriticalSection(&collector_lock_);
        UpdateItemTexts();
    }

    ~CodexUsagePlugin()
    {
        if (collector_process_ != nullptr) {
            CloseHandle(collector_process_);
            collector_process_ = nullptr;
        }
        DeleteCriticalSection(&collector_lock_);
    }

    struct OptionsDialogState {
        CodexUsagePlugin* plugin{};
        HWND interval_edit{};
        HWND language_combo{};
        HWND token_usage_combo{};
        HWND reset_credits_checkbox{};
        HWND status_text{};
        bool saved{};
    };

    UiLanguage CurrentLanguage() const
    {
        switch (language_mode_) {
        case LanguageMode::Chinese:
            return UiLanguage::Chinese;
        case LanguageMode::English:
            return UiLanguage::English;
        case LanguageMode::Auto:
        default:
            break;
        }

        if (app_ != nullptr)
            return LanguageFromLangId(app_->GetLanguageId());
        return LanguageFromLangId(GetUserDefaultUILanguage());
    }

    const LocalizedText& Text() const
    {
        return TextFor(CurrentLanguage());
    }

    void UpdateItemTexts()
    {
        const LocalizedText& text = Text();
        items_[0].SetLocalizedText(text.item_five_hour_name, text.item_five_hour_label);
        items_[1].SetLocalizedText(text.item_weekly_name, text.item_weekly_label);
    }

    std::wstring ConfigPath()
    {
        return JoinPath(DirectoryName(StatusPath()), L"codex_usage_plugin.ini");
    }

    void LoadSettings()
    {
        if (settings_loaded_)
            return;

        std::wstring path = ConfigPath();
        int value = static_cast<int>(GetPrivateProfileIntW(
            L"settings",
            L"refresh_interval_seconds",
            kDefaultRefreshIntervalSeconds,
            path.c_str()));
        refresh_interval_seconds_ = std::clamp(value, kMinRefreshIntervalSeconds, kMaxRefreshIntervalSeconds);
        wchar_t language_buffer[32]{};
        GetPrivateProfileStringW(
            L"settings",
            L"language",
            L"auto",
            language_buffer,
            static_cast<DWORD>(sizeof(language_buffer) / sizeof(language_buffer[0])),
            path.c_str());
        language_mode_ = LanguageModeFromConfig(language_buffer);
        wchar_t token_usage_buffer[32]{};
        GetPrivateProfileStringW(
            L"settings",
            L"token_usage_mode",
            L"account",
            token_usage_buffer,
            static_cast<DWORD>(sizeof(token_usage_buffer) / sizeof(token_usage_buffer[0])),
            path.c_str());
        token_usage_mode_ = TokenUsageModeFromConfig(token_usage_buffer);
        reset_credits_enabled_ = GetPrivateProfileIntW(
            L"settings",
            L"reset_credits_enabled",
            1,
            path.c_str()) != 0;
        settings_loaded_ = true;
        UpdateItemTexts();

        if (!FileExists(path))
            SaveSettings();
    }

    void SaveSettings()
    {
        std::wstring path = ConfigPath();
        EnsureDirectory(DirectoryName(path));
        std::wstring value = std::to_wstring(refresh_interval_seconds_);
        WritePrivateProfileStringW(L"settings", L"refresh_interval_seconds", value.c_str(), path.c_str());
        std::wstring language = LanguageModeToConfig(language_mode_);
        WritePrivateProfileStringW(L"settings", L"language", language.c_str(), path.c_str());
        std::wstring token_usage_mode = TokenUsageModeToConfig(token_usage_mode_);
        WritePrivateProfileStringW(L"settings", L"token_usage_mode", token_usage_mode.c_str(), path.c_str());
        WritePrivateProfileStringW(L"settings", L"reset_credits_enabled", reset_credits_enabled_ ? L"1" : L"0", path.c_str());
    }

    ULONGLONG RefreshIntervalMilliseconds()
    {
        LoadSettings();
        return static_cast<ULONGLONG>(refresh_interval_seconds_) * 1000ULL;
    }

    static LRESULT CALLBACK OptionsWndProc(HWND hwnd, UINT message, WPARAM w_param, LPARAM l_param)
    {
        auto* state = reinterpret_cast<OptionsDialogState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (message == WM_NCCREATE) {
            auto* create = reinterpret_cast<CREATESTRUCTW*>(l_param);
            state = reinterpret_cast<OptionsDialogState*>(create->lpCreateParams);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(state));
        }

        switch (message) {
        case WM_CREATE:
            if (state != nullptr)
                state->plugin->CreateOptionsControls(hwnd, *state);
            return 0;
        case WM_COMMAND:
            if (state != nullptr && state->plugin->HandleOptionsCommand(hwnd, *state, LOWORD(w_param)))
                return 0;
            break;
        case WM_CLOSE:
            DestroyWindow(hwnd);
            return 0;
        case WM_DESTROY:
            return 0;
        default:
            break;
        }
        return DefWindowProcW(hwnd, message, w_param, l_param);
    }

    int OptionsDpi() const
    {
        if (app_ != nullptr) {
            int dpi = app_->GetDPI(ITrafficMonitor::DPI_MAIN_WND);
            if (dpi > 0)
                return dpi;
        }
        return 96;
    }

    void CreatePathRow(
        HWND hwnd,
        int x,
        int y,
        int label_width,
        int edit_width,
        int open_width,
        int copy_width,
        int gap,
        const std::wstring& label,
        const std::wstring& path,
        const std::wstring& open_text,
        int open_id,
        int copy_id)
    {
        CreateChildControl(hwnd, L"STATIC", label, 0, 0, -1, x, y + ScaleForDpi(5, OptionsDpi()), label_width, ScaleForDpi(22, OptionsDpi()));
        HWND path_edit = CreateChildControl(
            hwnd,
            L"EDIT",
            path,
            WS_TABSTOP | ES_READONLY | ES_AUTOHSCROLL | WS_BORDER,
            WS_EX_CLIENTEDGE,
            -1,
            x + label_width + gap,
            y,
            edit_width,
            ScaleForDpi(25, OptionsDpi()));
        if (path_edit != nullptr) {
            SendMessageW(path_edit, EM_SETSEL, static_cast<WPARAM>(path.size()), static_cast<LPARAM>(path.size()));
            SendMessageW(path_edit, EM_SCROLLCARET, 0, 0);
        }

        int open_x = x + label_width + gap + edit_width + gap;
        int copy_x = open_x + open_width + gap;
        CreateChildControl(hwnd, L"BUTTON", open_text, WS_TABSTOP | BS_PUSHBUTTON, 0, open_id, open_x, y - ScaleForDpi(1, OptionsDpi()), open_width, ScaleForDpi(28, OptionsDpi()));
        CreateChildControl(hwnd, L"BUTTON", Text().button_copy, WS_TABSTOP | BS_PUSHBUTTON, 0, copy_id, copy_x, y - ScaleForDpi(1, OptionsDpi()), copy_width, ScaleForDpi(28, OptionsDpi()));
    }

    std::wstring OptionsStatusText() const
    {
        std::wstring status = snapshot_.status.empty() ? L"--" : snapshot_.status;
        if (!snapshot_.generated_at_local.empty() && snapshot_.generated_at_local != L"--")
            status += L"    " + std::wstring(Text().status_updated_at) + snapshot_.generated_at_local;
        if (!snapshot_.message.empty())
            status += L"    " + snapshot_.message;
        return status;
    }

    void SetOptionsStatusText(OptionsDialogState& state)
    {
        if (state.status_text != nullptr)
            SetWindowTextW(state.status_text, OptionsStatusText().c_str());
    }

    void CreateOptionsControls(HWND hwnd, OptionsDialogState& state)
    {
        const LocalizedText& text = Text();
        const int dpi = OptionsDpi();
        const int margin = ScaleForDpi(18, dpi);
        const int content_width = ScaleForDpi(760, dpi);
        const int group_x = margin;
        const int inner_x = margin + ScaleForDpi(14, dpi);
        const int gap = ScaleForDpi(8, dpi);
        const int label_width = ScaleForDpi(112, dpi);
        const int open_width = ScaleForDpi(94, dpi);
        const int copy_width = ScaleForDpi(64, dpi);
        const int path_edit_width = content_width - ScaleForDpi(28, dpi) - label_width - gap - open_width - gap - copy_width;

        int y = ScaleForDpi(14, dpi);
        CreateChildControl(hwnd, L"BUTTON", text.group_refresh_settings, BS_GROUPBOX, 0, -1, group_x, y, content_width, ScaleForDpi(188, dpi));
        CreateChildControl(hwnd, L"STATIC", text.label_refresh_interval, 0, 0, -1, inner_x, y + ScaleForDpi(31, dpi), label_width, ScaleForDpi(22, dpi));
        state.interval_edit = CreateChildControl(
            hwnd,
            L"EDIT",
            std::to_wstring(refresh_interval_seconds_),
            WS_TABSTOP | ES_AUTOHSCROLL | WS_BORDER,
            WS_EX_CLIENTEDGE,
            kIntervalEditId,
            inner_x + label_width + gap,
            y + ScaleForDpi(27, dpi),
            ScaleForDpi(76, dpi),
            ScaleForDpi(25, dpi));
        CreateChildControl(hwnd, L"STATIC", text.unit_seconds, 0, 0, -1, inner_x + label_width + gap + ScaleForDpi(84, dpi), y + ScaleForDpi(31, dpi), ScaleForDpi(34, dpi), ScaleForDpi(22, dpi));
        CreateChildControl(hwnd, L"STATIC", text.refresh_range_hint, 0, 0, -1, inner_x + label_width + gap + ScaleForDpi(130, dpi), y + ScaleForDpi(31, dpi), ScaleForDpi(470, dpi), ScaleForDpi(22, dpi));

        CreateChildControl(hwnd, L"STATIC", text.label_language, 0, 0, -1, inner_x, y + ScaleForDpi(68, dpi), label_width, ScaleForDpi(22, dpi));
        state.language_combo = CreateChildControl(
            hwnd,
            L"COMBOBOX",
            L"",
            WS_TABSTOP | CBS_DROPDOWNLIST | CBS_HASSTRINGS,
            0,
            kLanguageComboId,
            inner_x + label_width + gap,
            y + ScaleForDpi(64, dpi),
            ScaleForDpi(150, dpi),
            ScaleForDpi(120, dpi));
        if (state.language_combo != nullptr) {
            SendMessageW(state.language_combo, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.language_auto));
            SendMessageW(state.language_combo, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.language_chinese));
            SendMessageW(state.language_combo, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.language_english));
            SendMessageW(state.language_combo, CB_SETCURSEL, static_cast<WPARAM>(LanguageModeToComboIndex(language_mode_)), 0);
        }

        CreateChildControl(hwnd, L"STATIC", text.label_token_usage_mode, 0, 0, -1, inner_x, y + ScaleForDpi(102, dpi), label_width, ScaleForDpi(22, dpi));
        state.token_usage_combo = CreateChildControl(
            hwnd,
            L"COMBOBOX",
            L"",
            WS_TABSTOP | CBS_DROPDOWNLIST | CBS_HASSTRINGS,
            0,
            kTokenUsageModeComboId,
            inner_x + label_width + gap,
            y + ScaleForDpi(98, dpi),
            ScaleForDpi(220, dpi),
            ScaleForDpi(100, dpi));
        if (state.token_usage_combo != nullptr) {
            SendMessageW(state.token_usage_combo, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.token_usage_account));
            SendMessageW(state.token_usage_combo, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(text.token_usage_local));
            SendMessageW(state.token_usage_combo, CB_SETCURSEL, static_cast<WPARAM>(TokenUsageModeToComboIndex(token_usage_mode_)), 0);
        }

        state.reset_credits_checkbox = CreateChildControl(
            hwnd,
            L"BUTTON",
            text.label_reset_credits,
            WS_TABSTOP | BS_AUTOCHECKBOX,
            0,
            kResetCreditsCheckboxId,
            inner_x + label_width + gap,
            y + ScaleForDpi(136, dpi),
            ScaleForDpi(260, dpi),
            ScaleForDpi(24, dpi));
        if (state.reset_credits_checkbox != nullptr)
            SendMessageW(state.reset_credits_checkbox, BM_SETCHECK, reset_credits_enabled_ ? BST_CHECKED : BST_UNCHECKED, 0);

        y += ScaleForDpi(200, dpi);
        CreateChildControl(hwnd, L"BUTTON", text.group_file_locations, BS_GROUPBOX, 0, -1, group_x, y, content_width, ScaleForDpi(158, dpi));
        const int row_x = inner_x;
        const int first_row_y = y + ScaleForDpi(32, dpi);
        const int row_step = ScaleForDpi(40, dpi);
        CreatePathRow(hwnd, row_x, first_row_y, label_width, path_edit_width, open_width, copy_width, gap, text.label_status_json, StatusPath(), text.button_open_json, kOpenJsonButtonId, kCopyJsonButtonId);
        CreatePathRow(hwnd, row_x, first_row_y + row_step, label_width, path_edit_width, open_width, copy_width, gap, text.label_diagnostic_log, LogPath(), text.button_open_log, kOpenLogButtonId, kCopyLogButtonId);
        CreatePathRow(hwnd, row_x, first_row_y + row_step * 2, label_width, path_edit_width, open_width, copy_width, gap, text.label_collector_script, CollectorScriptPath(), text.button_open_script, kOpenScriptButtonId, kCopyScriptButtonId);

        y += ScaleForDpi(170, dpi);
        CreateChildControl(hwnd, L"BUTTON", text.group_current_status, BS_GROUPBOX, 0, -1, group_x, y, content_width, ScaleForDpi(64, dpi));
        CreateChildControl(hwnd, L"STATIC", text.label_status, 0, 0, -1, inner_x, y + ScaleForDpi(31, dpi), label_width, ScaleForDpi(22, dpi));
        state.status_text = CreateChildControl(hwnd, L"STATIC", L"", 0, 0, -1, inner_x + label_width + gap, y + ScaleForDpi(31, dpi), content_width - ScaleForDpi(28, dpi) - label_width - gap, ScaleForDpi(22, dpi));
        SetOptionsStatusText(state);

        y += ScaleForDpi(82, dpi);
        const int close_width = ScaleForDpi(86, dpi);
        const int refresh_width = ScaleForDpi(112, dpi);
        const int save_width = ScaleForDpi(132, dpi);
        const int button_height = ScaleForDpi(30, dpi);
        const int close_x = group_x + content_width - close_width;
        const int refresh_x = close_x - gap - refresh_width;
        const int save_x = refresh_x - gap - save_width;
        CreateChildControl(hwnd, L"BUTTON", text.button_save_refresh, WS_TABSTOP | BS_DEFPUSHBUTTON, 0, IDOK, save_x, y, save_width, button_height);
        CreateChildControl(hwnd, L"BUTTON", text.button_refresh_now, WS_TABSTOP | BS_PUSHBUTTON, 0, kRefreshButtonId, refresh_x, y, refresh_width, button_height);
        CreateChildControl(hwnd, L"BUTTON", text.button_close, WS_TABSTOP | BS_PUSHBUTTON, 0, IDCANCEL, close_x, y, close_width, button_height);
    }

    void CopyPathToClipboard(HWND hwnd, const std::wstring& path)
    {
        if (CopyTextToClipboard(hwnd, path)) {
            Notify(Text().notify_path_copied);
            return;
        }
        MessageBoxW(hwnd, Text().copy_failed_message, L"Codex Usage", MB_OK | MB_ICONWARNING);
    }

    void OpenExistingTextFile(HWND hwnd, const std::wstring& path, const wchar_t* label)
    {
        if (!FileExists(path)) {
            std::wstring message = Text().not_found_prefix;
            message += label;
            message += L": ";
            message += path;
            MessageBoxW(hwnd, message.c_str(), L"Codex Usage", MB_OK | MB_ICONWARNING);
            return;
        }

        std::wstring params = QuoteArg(path);
        ShellExecuteW(hwnd, L"open", L"notepad.exe", params.c_str(), nullptr, SW_SHOWNORMAL);
    }

    bool HandleOptionsCommand(HWND hwnd, OptionsDialogState& state, int command_id)
    {
        switch (command_id) {
        case IDOK: {
            wchar_t buffer[32]{};
            GetWindowTextW(state.interval_edit, buffer, static_cast<int>(sizeof(buffer) / sizeof(buffer[0])));
            auto parsed = ParseRefreshIntervalSeconds(buffer);
            if (!parsed) {
                std::wstring message = std::wstring(Text().refresh_interval_validation_prefix) + std::to_wstring(kMinRefreshIntervalSeconds) + L"-" + std::to_wstring(kMaxRefreshIntervalSeconds) + Text().refresh_interval_validation_suffix;
                MessageBoxW(hwnd, message.c_str(), L"Codex Usage", MB_OK | MB_ICONWARNING);
                SetFocus(state.interval_edit);
                return true;
            }

            refresh_interval_seconds_ = *parsed;
            if (state.language_combo != nullptr) {
                int selected = static_cast<int>(SendMessageW(state.language_combo, CB_GETCURSEL, 0, 0));
                language_mode_ = LanguageModeFromComboIndex(selected);
                UpdateItemTexts();
            }
            if (state.token_usage_combo != nullptr) {
                int selected = static_cast<int>(SendMessageW(state.token_usage_combo, CB_GETCURSEL, 0, 0));
                token_usage_mode_ = TokenUsageModeFromComboIndex(selected);
            }
            if (state.reset_credits_checkbox != nullptr)
                reset_credits_enabled_ = SendMessageW(state.reset_credits_checkbox, BM_GETCHECK, 0, 0) == BST_CHECKED;
            SaveSettings();
            last_collector_launch_tick_ = 0;
            LaunchCollector(true, true);
            LoadSnapshot();
            state.saved = true;
            DestroyWindow(hwnd);
            return true;
        }
        case IDCANCEL:
            DestroyWindow(hwnd);
            return true;
        case kRefreshButtonId:
            LaunchCollector(true, true);
            LoadSnapshot();
            SetOptionsStatusText(state);
            MessageBoxW(hwnd, Text().refresh_done_message, L"Codex Usage", MB_OK | MB_ICONINFORMATION);
            return true;
        case kOpenJsonButtonId:
            OpenTextFile(StatusPath());
            return true;
        case kOpenLogButtonId:
            OpenTextFile(LogPath());
            return true;
        case kOpenScriptButtonId:
            OpenExistingTextFile(hwnd, CollectorScriptPath(), Text().label_collector_script);
            return true;
        case kCopyJsonButtonId:
            CopyPathToClipboard(hwnd, StatusPath());
            return true;
        case kCopyLogButtonId:
            CopyPathToClipboard(hwnd, LogPath());
            return true;
        case kCopyScriptButtonId:
            CopyPathToClipboard(hwnd, CollectorScriptPath());
            return true;
        default:
            return false;
        }
    }

    OptionReturn RunOptionsDialog(HWND parent)
    {
        LoadSettings();
        LoadSnapshot();

        const wchar_t* class_name = L"CodexUsageOptionsWindow";
        static bool registered = false;
        if (!registered) {
            WNDCLASSEXW window_class{};
            window_class.cbSize = sizeof(window_class);
            window_class.lpfnWndProc = OptionsWndProc;
            window_class.hInstance = g_module;
            window_class.hCursor = LoadCursorW(nullptr, IDC_ARROW);
            window_class.hbrBackground = reinterpret_cast<HBRUSH>(COLOR_WINDOW + 1);
            window_class.lpszClassName = class_name;
            registered = RegisterClassExW(&window_class) != 0 || GetLastError() == ERROR_CLASS_ALREADY_EXISTS;
        }

        OptionsDialogState state{};
        state.plugin = this;
        const int dpi = OptionsDpi();
        const int window_width = ScaleForDpi(820, dpi);
        const int window_height = ScaleForDpi(550, dpi);

        HWND hwnd = CreateWindowExW(
            WS_EX_DLGMODALFRAME,
            class_name,
            Text().options_title,
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            window_width,
            window_height,
            parent,
            nullptr,
            g_module,
            &state);
        if (hwnd == nullptr)
            return OR_OPTION_UNCHANGED;

        CenterWindowOnParent(hwnd, parent);
        if (parent != nullptr && IsWindow(parent))
            EnableWindow(parent, FALSE);
        ShowWindow(hwnd, SW_SHOW);
        UpdateWindow(hwnd);

        MSG msg{};
        while (IsWindow(hwnd) && GetMessageW(&msg, nullptr, 0, 0) > 0) {
            if (!IsDialogMessageW(hwnd, &msg)) {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }

        if (parent != nullptr && IsWindow(parent)) {
            EnableWindow(parent, TRUE);
            SetActiveWindow(parent);
        }
        return state.saved ? OR_OPTION_CHANGED : OR_OPTION_UNCHANGED;
    }

    std::wstring StatusPath()
    {
        std::wstring override_path = GetEnvironmentString(L"CODEX_TRAFFICMONITOR_USAGE_JSON");
        if (!override_path.empty())
            return override_path;

        if (!status_path_.empty())
            return status_path_;

        if (!config_dir_.empty()) {
            status_path_ = JoinPath(JoinPath(config_dir_, L"CodexUsage"), L"codex_usage_status.json");
            return status_path_;
        }

        std::wstring user_profile = GetEnvironmentString(L"USERPROFILE");
        if (!user_profile.empty()) {
            status_path_ = JoinPath(JoinPath(JoinPath(user_profile, L".codex"), L"trafficmonitor"), L"codex_usage_status.json");
            return status_path_;
        }

        status_path_ = JoinPath(GetModuleDirectory(), L"codex_usage_status.json");
        return status_path_;
    }

    std::wstring LogPath()
    {
        return JoinPath(DirectoryName(StatusPath()), L"codex_usage_plugin.log");
    }

    std::wstring CollectorScriptPath() const
    {
        std::wstring module_dir = GetModuleDirectory();
        std::vector<std::wstring> candidates{
            JoinPath(JoinPath(module_dir, L"scripts"), L"update_codex_usage.ps1"),
            JoinPath(JoinPath(JoinPath(module_dir, L"CodexUsage"), L"scripts"), L"update_codex_usage.ps1"),
            JoinPath(module_dir, L"update_codex_usage.ps1")
        };
        for (const auto& candidate : candidates) {
            if (FileExists(candidate))
                return candidate;
        }
        return candidates.front();
    }

    void Notify(const std::wstring& message)
    {
        if (app_ != nullptr)
            app_->ShowNotifyMessage(message.c_str());
    }

    void WriteLog(const std::wstring& message)
    {
        std::wstring line = NowLocalText() + L" " + message + L"\r\n";
        AppendUtf8File(LogPath(), WideToUtf8(line));
    }

    void WriteStatusSnapshot(const std::wstring& status, const std::wstring& message, const std::wstring& reset_display)
    {
        std::ostringstream json;
        json << "{\n"
             << "  \"schema_version\": 1,\n"
             << "  \"status\": \"" << JsonEscapeUtf8(status) << "\",\n"
             << "  \"message\": \"" << JsonEscapeUtf8(message) << "\",\n"
             << "  \"generated_at_local\": \"" << JsonEscapeUtf8(NowLocalText()) << "\",\n"
             << "  \"five_hour_display\": \"--\",\n"
             << "  \"five_hour_remaining_percent\": null,\n"
             << "  \"weekly_display\": \"--\",\n"
             << "  \"weekly_remaining_percent\": null,\n"
             << "  \"reset_display\": \"" << JsonEscapeUtf8(reset_display) << "\",\n"
             << "  \"today_tokens_display\": \"--\",\n"
             << "  \"today_token_mode\": \"" << JsonEscapeUtf8(TokenUsageModeToConfig(token_usage_mode_)) << "\",\n"
             << "  \"today_input_tokens_display\": \"--\",\n"
             << "  \"today_output_tokens_display\": \"--\",\n"
             << "  \"today_cached_input_tokens_display\": \"--\",\n"
             << "  \"today_model_usage_tooltip\": \"\",\n"
             << "  \"rate_limits_source\": \"plugin\",\n"
             << "  \"today_token_source\": \"plugin\",\n"
             << "  \"reset_credits_status\": \"error\",\n"
             << "  \"reset_credits_message\": \"plugin snapshot\",\n"
             << "  \"reset_credits_available_count\": null,\n"
             << "  \"reset_credits\": [],\n"
             << "  \"reset_credits_tooltip\": \"\"\n"
             << "}\n";
        WriteUtf8File(StatusPath(), json.str());
    }

    std::wstring PowerShellPath() const
    {
        std::wstring system_dir(MAX_PATH, L'\0');
        UINT written = GetSystemDirectoryW(system_dir.data(), static_cast<UINT>(system_dir.size()));
        if (written > 0 && written < system_dir.size()) {
            system_dir.resize(written);
            std::wstring candidate = JoinPath(JoinPath(JoinPath(system_dir, L"WindowsPowerShell"), L"v1.0"), L"powershell.exe");
            if (FileExists(candidate))
                return candidate;
        }
        return L"powershell.exe";
    }

    void OpenTextFile(const std::wstring& path)
    {
        EnsureDirectory(DirectoryName(path));
        if (!FileExists(path)) {
            WriteUtf8File(path, "{}\r\n");
        }
        std::wstring params = QuoteArg(path);
        ShellExecuteW(nullptr, L"open", L"notepad.exe", params.c_str(), nullptr, SW_SHOWNORMAL);
    }

    void CloseCollectorProcessIfFinished()
    {
        if (collector_process_ == nullptr)
            return;

        DWORD wait_result = WaitForSingleObject(collector_process_, 0);
        if (wait_result != WAIT_OBJECT_0)
            return;

        DWORD exit_code = 0;
        if (GetExitCodeProcess(collector_process_, &exit_code))
            WriteLog(std::wstring(Text().log_collector_exit) + std::to_wstring(exit_code));
        CloseHandle(collector_process_);
        collector_process_ = nullptr;
    }

    bool IsCollectorRunning()
    {
        CloseCollectorProcessIfFinished();
        if (collector_process_ == nullptr)
            return false;
        DWORD wait_result = WaitForSingleObject(collector_process_, 0);
        if (wait_result == WAIT_TIMEOUT)
            return true;
        CloseCollectorProcessIfFinished();
        return collector_process_ != nullptr;
    }

    bool LaunchCollector(bool force, bool wait)
    {
        CriticalSectionScope collector_guard(collector_lock_);
        LoadSettings();
        if (IsCollectorRunning()) {
            WriteLog(Text().collector_running_notify);
            if (force)
                Notify(Text().collector_running_notify);
            return false;
        }

        const ULONGLONG now = GetTickCount64();
        if (!force && last_collector_launch_tick_ != 0 && now - last_collector_launch_tick_ < RefreshIntervalMilliseconds())
            return false;

        std::wstring script = CollectorScriptPath();
        if (!FileExists(script)) {
            std::wstring message = std::wstring(Text().missing_collector_script_prefix) + script;
            WriteLog(message);
            WriteStatusSnapshot(L"error", message, Text().reset_script_missing);
            return false;
        }

        std::wstring output_path = StatusPath();
        std::wstring log_path = LogPath();
        EnsureDirectory(DirectoryName(output_path));

        if (!FileExists(output_path))
            WriteStatusSnapshot(L"collecting", Text().collecting_message, Text().reset_collecting);

        std::wstring powershell = PowerShellPath();
        std::wstring command = QuoteArg(powershell);
        command += L" -NoProfile -ExecutionPolicy Bypass -File ";
        command += QuoteArg(script);
        command += L" -OutputPath ";
        command += QuoteArg(output_path);
        command += L" -LogPath ";
        command += QuoteArg(log_path);
        command += L" -Language ";
        command += QuoteArg(LanguageArgument(CurrentLanguage()));
        command += L" -ResetCreditsMode ";
        command += QuoteArg(reset_credits_enabled_ ? L"enabled" : L"disabled");
        command += L" -TokenUsageMode ";
        command += QuoteArg(TokenUsageModeArgument(token_usage_mode_));

        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        startup.dwFlags = STARTF_USESHOWWINDOW;
        startup.wShowWindow = SW_HIDE;
        PROCESS_INFORMATION process{};

        WriteLog(std::wstring(Text().log_start_collector) + command);
        std::vector<wchar_t> mutable_command(command.begin(), command.end());
        mutable_command.push_back(L'\0');
        if (CreateProcessW(nullptr, mutable_command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr, GetModuleDirectory().c_str(), &startup, &process)) {
            CloseHandle(process.hThread);
            collector_process_ = process.hProcess;
            DWORD exit_code = STILL_ACTIVE;
            if (wait) {
                DWORD wait_result = WaitForSingleObject(collector_process_, 15000);
                if (wait_result == WAIT_OBJECT_0 && GetExitCodeProcess(collector_process_, &exit_code)) {
                    WriteLog(std::wstring(Text().log_collector_exit) + std::to_wstring(exit_code));
                    CloseHandle(collector_process_);
                    collector_process_ = nullptr;
                } else if (wait_result == WAIT_TIMEOUT) {
                    WriteLog(Text().log_collector_timeout);
                    Notify(Text().collector_running_notify);
                } else {
                    DWORD error = GetLastError();
                    WriteLog(std::wstring(Text().log_collector_wait_failed) + FormatLastError(error));
                    CloseHandle(collector_process_);
                    collector_process_ = nullptr;
                }
            }
            last_collector_launch_tick_ = now;
            return true;
        }

        DWORD error = GetLastError();
        std::wstring message = std::wstring(Text().powershell_launch_failed_prefix) + FormatLastError(error);
        WriteLog(message);
        WriteStatusSnapshot(L"error", message, Text().reset_launch_failed);
        Notify(message);
        return false;
    }

    void LoadSnapshot()
    {
        LoadSettings();
        std::wstring path = StatusPath();
        auto content = ReadFileUtf8(path);
        if (!content) {
            UsageSnapshot waiting;
            waiting.message = FileExists(CollectorScriptPath()) ? Text().waiting_for_collection : Text().missing_script_or_status;
            waiting.reset_display = Text().reset_collecting;
            waiting.tooltip = BuildTooltip(waiting, CurrentLanguage());
            snapshot_ = waiting;
            return;
        }

        const std::string& json = *content;
        UsageSnapshot next;
        next.five_hour_display = ExtractJsonString(json, "five_hour_display", L"--");
        next.weekly_display = ExtractJsonString(json, "weekly_display", L"--");
        next.reset_display = ExtractJsonString(json, "reset_display", L"--");
        next.status = ExtractJsonString(json, "status", L"unknown");
        next.message = ExtractJsonString(json, "message", L"");
        next.generated_at_local = ExtractJsonString(json, "generated_at_local", L"--");
        next.plan_type = ExtractJsonString(json, "plan_type", L"--");
        next.rate_source = ExtractJsonString(json, "rate_limits_source", L"--");
        next.collection_diagnostics_tooltip = ExtractJsonString(json, "collection_diagnostics_tooltip", L"");
        next.today_tokens_display = ExtractJsonString(json, "today_tokens_display", L"--");
        next.today_token_mode = ExtractJsonString(json, "today_token_mode", L"account");
        next.today_input_tokens_display = ExtractJsonString(json, "today_input_tokens_display", L"--");
        next.today_output_tokens_display = ExtractJsonString(json, "today_output_tokens_display", L"--");
        next.today_cached_input_tokens_display = ExtractJsonString(json, "today_cached_input_tokens_display", L"--");
        next.today_model_usage_tooltip = ExtractJsonString(json, "today_model_usage_tooltip", L"");
        next.reset_credits_tooltip = ExtractJsonString(json, "reset_credits_tooltip", L"");
        if (!reset_credits_enabled_)
            next.reset_credits_tooltip.clear();

        if (auto value = RemainingPercentFromJson(json, "five_hour_remaining_percent", "five_hour_used_percent"))
            next.five_hour_graph = static_cast<float>(std::max(0.0, std::min(1.0, *value / 100.0)));
        if (auto value = RemainingPercentFromJson(json, "weekly_remaining_percent", "weekly_used_percent"))
            next.weekly_graph = static_cast<float>(std::max(0.0, std::min(1.0, *value / 100.0)));

        next.tooltip = BuildTooltip(next, CurrentLanguage());

        snapshot_ = next;
    }

    std::array<CodexUsageItem, 2> items_;
    UsageSnapshot snapshot_;
    std::wstring config_dir_;
    std::wstring status_path_;
    ITrafficMonitor* app_{};
    bool settings_loaded_{};
    int refresh_interval_seconds_{kDefaultRefreshIntervalSeconds};
    LanguageMode language_mode_{LanguageMode::Auto};
    TokenUsageMode token_usage_mode_{TokenUsageMode::Account};
    bool reset_credits_enabled_{true};
    ULONGLONG last_collector_launch_tick_{};
    HANDLE collector_process_{};
    CRITICAL_SECTION collector_lock_{};
};

const wchar_t* CodexUsageItem::GetItemValueText() const
{
    return plugin_.ItemText(kind_);
}

bool CodexUsageItem::IsCustomDraw() const
{
    return kind_ == ItemKind::FiveHour || kind_ == ItemKind::Weekly;
}

int CodexUsageItem::GetItemWidth() const
{
    return IsCustomDraw() ? 96 : 0;
}

int CodexUsageItem::GetItemWidthEx(void* hDC) const
{
    if (!IsCustomDraw())
        return 0;

    HDC dc = static_cast<HDC>(hDC);
    if (dc == nullptr)
        return GetItemWidth();

    const int padding = 4;
    const int gap = 6;
    const int accent_width = 3;
    const int label_slot_width = QuotaLabelSlotWidth(dc);
    const int value_width = QuotaPercentSlotWidth(dc);
    return padding * 2 + accent_width + gap + label_slot_width + gap + kQuotaBarWidth + kQuotaValueGap + value_width;
}

void CodexUsageItem::DrawItem(void* hDC, int x, int y, int w, int h, bool dark_mode)
{
    if (!IsCustomDraw())
        return;

    DrawQuotaBar(
        static_cast<HDC>(hDC),
        GetItemLableText(),
        plugin_.ItemText(kind_),
        GetItemValueSampleText(),
        plugin_.GraphValue(kind_),
        x,
        y,
        w,
        h,
        dark_mode);
}

int CodexUsageItem::IsDrawResourceUsageGraph() const
{
    return 0;
}

float CodexUsageItem::GetResourceUsageGraphValue() const
{
    return plugin_.GraphValue(kind_);
}

int CodexUsageItem::OnMouseEvent(MouseEventType type, int, int, void*, int)
{
    if (type == MT_DBCLICKED) {
        plugin_.RefreshNow();
        return 1;
    }
    return 0;
}

} // namespace

#ifndef CODEX_USAGE_PLUGIN_TEST
extern "C" __declspec(dllexport) ITMPlugin* TMPluginGetInstance()
{
    return &CodexUsagePlugin::Instance();
}

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = module;
        DisableThreadLibraryCalls(module);
    }
    return TRUE;
}
#endif

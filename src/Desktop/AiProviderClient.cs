using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace ShakilITAssistant.Desktop;

public sealed class AiProviderClient
{
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(35) };

    public async Task<string> AskAsync(string systemPrompt, string userPrompt, CancellationToken cancellationToken = default)
    {
        var saved = ProviderSettingsStore.Load();
        var providers = saved is null
            ? new[] { ReadEnvironmentProvider("PRIMARY"), ReadEnvironmentProvider("FALLBACK") }
                .Where(p => p is not null).Cast<Provider>().ToArray()
            : new[]
            {
                MakeProvider("PRIMARY", saved.PrimaryUrl, saved.PrimaryKey, saved.PrimaryModel),
                MakeProvider("FALLBACK", saved.FallbackUrl, saved.FallbackKey, saved.FallbackModel)
            }.Where(p => p is not null).Cast<Provider>().ToArray();

        if (providers.Length == 0)
            throw new InvalidOperationException("AI Provider সেট করা নেই। Settings > AI Provider Management থেকে সেট করুন।");

        var failures = new List<string>();
        foreach (var provider in providers)
        {
            try { return await SendAsync(provider, systemPrompt, userPrompt, cancellationToken); }
            catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or InvalidOperationException)
            { failures.Add($"{provider.Name}: {ex.Message}"); }
        }
        throw new InvalidOperationException("সব AI Provider ব্যর্থ হয়েছে। " + string.Join(" | ", failures));
    }

    private static Provider? ReadEnvironmentProvider(string slot) => MakeProvider(slot,
        Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_URL"),
        Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_KEY"),
        Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_MODEL"));

    private static Provider? MakeProvider(string name, string? url, string? key, string? model)
    {
        if (string.IsNullOrWhiteSpace(url) || string.IsNullOrWhiteSpace(model)) return null;
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) || uri.Scheme != Uri.UriSchemeHttps)
            throw new InvalidOperationException($"{name} URL অবশ্যই HTTPS হতে হবে।");
        return new Provider(name, uri, key ?? string.Empty, model);
    }

    private async Task<string> SendAsync(Provider provider, string systemPrompt, string userPrompt, CancellationToken token)
    {
        var endpoint = provider.BaseUrl.AbsoluteUri.TrimEnd('/');
        if (!endpoint.EndsWith("/chat/completions", StringComparison.OrdinalIgnoreCase)) endpoint += "/chat/completions";
        using var request = new HttpRequestMessage(HttpMethod.Post, endpoint);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        if (!string.IsNullOrWhiteSpace(provider.ApiKey))
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", provider.ApiKey);
        var payload = new { model = provider.Model, temperature = 0.1, messages = new[] {
            new { role = "system", content = systemPrompt }, new { role = "user", content = userPrompt } } };
        request.Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
        using var response = await _http.SendAsync(request, token);
        var body = await response.Content.ReadAsStringAsync(token);
        if (!response.IsSuccessStatusCode)
            throw new HttpRequestException($"HTTP {(int)response.StatusCode}: {body[..Math.Min(body.Length, 400)]}");
        using var json = JsonDocument.Parse(body);
        return json.RootElement.GetProperty("choices")[0].GetProperty("message").GetProperty("content").GetString()
            ?? throw new InvalidOperationException("Provider returned an empty response.");
    }
    private sealed record Provider(string Name, Uri BaseUrl, string ApiKey, string Model);
}
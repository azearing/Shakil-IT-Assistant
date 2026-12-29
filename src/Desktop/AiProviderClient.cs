using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace ShakilITAssistant.Desktop;

public sealed class AiProviderClient
{
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(35) };

    // Configure providers through Windows environment variables. Never store API keys in source control.
    // SHAKIL_AI_PRIMARY_URL, SHAKIL_AI_PRIMARY_KEY, SHAKIL_AI_PRIMARY_MODEL
    // SHAKIL_AI_FALLBACK_URL, SHAKIL_AI_FALLBACK_KEY, SHAKIL_AI_FALLBACK_MODEL
    public async Task<string> AskAsync(string systemPrompt, string userPrompt, CancellationToken cancellationToken = default)
    {
        var providers = new[]
        {
            ReadProvider("PRIMARY"),
            ReadProvider("FALLBACK")
        }.Where(p => p is not null).Cast<Provider>().ToArray();

        if (providers.Length == 0)
            throw new InvalidOperationException("AI provider is not configured. Set the SHAKIL_AI_PRIMARY_* environment variables.");

        var failures = new List<string>();
        foreach (var provider in providers)
        {
            try { return await SendAsync(provider, systemPrompt, userPrompt, cancellationToken); }
            catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or InvalidOperationException)
            {
                failures.Add($"{provider.Name}: {ex.Message}");
            }
        }
        throw new InvalidOperationException("All configured AI providers failed. " + string.Join(" | ", failures));
    }

    private static Provider? ReadProvider(string slot)
    {
        var url = Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_URL");
        var key = Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_KEY");
        var model = Environment.GetEnvironmentVariable($"SHAKIL_AI_{slot}_MODEL");
        if (string.IsNullOrWhiteSpace(url) || string.IsNullOrWhiteSpace(model)) return null;
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) || uri.Scheme != Uri.UriSchemeHttps)
            throw new InvalidOperationException($"SHAKIL_AI_{slot}_URL must be a valid HTTPS URL.");
        return new Provider(slot, uri, key ?? string.Empty, model);
    }

    private async Task<string> SendAsync(Provider provider, string systemPrompt, string userPrompt, CancellationToken token)
    {
        var endpoint = provider.BaseUrl.AbsoluteUri.TrimEnd('/');
        if (!endpoint.EndsWith("/chat/completions", StringComparison.OrdinalIgnoreCase))
            endpoint += "/chat/completions";

        using var request = new HttpRequestMessage(HttpMethod.Post, endpoint);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        if (!string.IsNullOrWhiteSpace(provider.ApiKey))
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", provider.ApiKey);

        var payload = new
        {
            model = provider.Model,
            temperature = 0.1,
            messages = new[]
            {
                new { role = "system", content = systemPrompt },
                new { role = "user", content = userPrompt }
            }
        };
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

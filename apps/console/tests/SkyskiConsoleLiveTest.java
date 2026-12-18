package run.halo.oauth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

import java.net.CookieManager;
import java.net.CookiePolicy;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;
import org.springframework.security.oauth2.client.registration.ClientRegistration;
import org.springframework.security.oauth2.client.web.server.ServerOAuth2AuthorizedClientRepository;
import org.springframework.security.oauth2.client.web.server.WebSessionOAuth2ServerAuthorizationRequestRepository;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.ClientAuthenticationMethod;
import org.springframework.security.oauth2.core.endpoint.OAuth2AuthorizationRequest;
import org.springframework.security.oauth2.core.oidc.user.OidcUser;
import org.springframework.security.core.context.SecurityContext;
import org.springframework.security.web.server.context.ServerSecurityContextRepository;
import org.springframework.security.web.server.savedrequest.WebSessionServerRequestCache;
import org.springframework.security.web.server.util.matcher.PathPatternParserServerWebExchangeMatcher;
import org.springframework.web.server.WebFilterChain;
import reactor.core.publisher.Mono;

class SkyskiConsoleLiveTest {
    static final String C="https://console.skyski.test";
    static final String CALLBACK="https://halo.skyski.test/login/oauth2/code/sso";
    static final Duration WAIT=Duration.ofSeconds(20);
    static String env(String key) {
        String v=System.getenv(key);
        assertThat(v).as(key).isNotBlank();
        return v;
    }
    static HttpClient browser() {
        return HttpClient.newBuilder().cookieHandler(new CookieManager(null,CookiePolicy.ACCEPT_ALL))
            .followRedirects(HttpClient.Redirect.NEVER).connectTimeout(WAIT).build();
    }
    static HttpResponse<String> get(HttpClient b,String url) throws Exception {
        return b.send(HttpRequest.newBuilder(URI.create(url)).timeout(WAIT).GET().build(),HttpResponse.BodyHandlers.ofString());
    }
    static HttpResponse<String> post(HttpClient b,String path,String body) throws Exception {
        return b.send(HttpRequest.newBuilder(URI.create(C+path)).timeout(WAIT)
            .header("Content-Type","application/json").header("Origin",C)
            .header("X-Skyski-Request","1").POST(HttpRequest.BodyPublishers.ofString(body)).build(),
            HttpResponse.BodyHandlers.ofString());
    }
    static void login(HttpClient b,String name,String code) throws Exception {
        assertThat(post(b,"/api/login","{\"name\":\""+name+"\",\"password\":\""+env("HALO_TEST_PASSWORD")+"\"}").statusCode()).isEqualTo(200);
        assertThat(get(b,C+"/api/me").statusCode()).isEqualTo(401);
        assertThat(post(b,"/api/verify","{\"code\":\""+code+"\"}").statusCode()).isEqualTo(200);
    }
    static String authorize(String state) {
        return C+"/oidc/authorize?"+Map.of("client_id","halo","redirect_uri",CALLBACK,
            "scope","openid profile","response_type","code","state",state).entrySet().stream()
            .map(e->URLEncoder.encode(e.getKey(),StandardCharsets.UTF_8)+"="+URLEncoder.encode(e.getValue(),StandardCharsets.UTF_8))
            .collect(Collectors.joining("&"));
    }
    record Result(String location,OidcUser principal) {}
    Result callback(String url,String state) {
        var reg=ClientRegistration.withRegistrationId("sso")
            .clientId("halo").clientSecret(env("HALO_TEST_SECRET"))
            .clientAuthenticationMethod(ClientAuthenticationMethod.CLIENT_SECRET_BASIC)
            .authorizationGrantType(AuthorizationGrantType.AUTHORIZATION_CODE)
            .redirectUri(CALLBACK).authorizationUri(C+"/oidc/authorize")
            .tokenUri(C+"/oidc/token").jwkSetUri(C+"/oidc/jwks").issuerUri(C)
            .userInfoUri(C+"/oidc/userinfo").userNameAttributeName("sub")
            .scope("openid","profile").build();
        var configuration=mock(Oauth2LoginConfiguration.class);
        when(configuration.getAuthenticationMatcher()).thenReturn(
            new PathPatternParserServerWebExchangeMatcher("/login/oauth2/code/{registrationId}"));
        when(configuration.getClientRegistrationRepository()).thenReturn(id->Mono.just(reg));
        var authorized=mock(ServerOAuth2AuthorizedClientRepository.class);
        when(authorized.saveAuthorizedClient(any(),any(),any())).thenReturn(Mono.empty());
        when(configuration.getAuthorizedClientRepository()).thenReturn(authorized);
        when(configuration.getRequestCache()).thenReturn(new WebSessionServerRequestCache());
        var contexts=mock(ServerSecurityContextRepository.class);
        var actual=new java.util.concurrent.atomic.AtomicReference<SecurityContext>();
        when(contexts.save(any(),any())).thenAnswer(invocation->{
            actual.set(invocation.getArgument(1));return Mono.empty();
        });
        var filter=new HaloOAuth2AuthenticationWebFilter(configuration,contexts,new OAuth2Properties());
        var exchange=MockServerWebExchange.from(MockServerHttpRequest.get(url));
        var request=OAuth2AuthorizationRequest.authorizationCode().authorizationUri(C+"/oidc/authorize")
            .clientId("halo").redirectUri(CALLBACK).state(state).scopes(java.util.Set.of("openid","profile"))
            .attributes(a->a.put("registration_id","sso")).build();
        new WebSessionOAuth2ServerAuthorizationRequestRepository()
            .saveAuthorizationRequest(request,exchange).block(WAIT);
        var chain=mock(WebFilterChain.class);
        when(chain.filter(any())).thenReturn(Mono.empty());
        filter.filter(exchange,chain).block(WAIT);
        var saved=actual.get();
        return new Result(exchange.getResponse().getHeaders().getFirst(HttpHeaders.LOCATION),
            saved==null?null:(OidcUser)saved.getAuthentication().getPrincipal());
    }
    @Test void nativeHaloFilterAuthenticatesRealConsole() throws Exception {
        String state=UUID.randomUUID().toString();
        var member=browser();
        assertThat(get(member,authorize(state)).statusCode()).isEqualTo(200);
        login(member,"member01",env("HALO_MEMBER_CODE"));
        var denied=get(member,authorize(state));
        assertThat(denied.statusCode()).isEqualTo(303);
        assertThat(denied.headers().firstValue("location").orElseThrow()).contains("access_denied");
        var owner=browser();
        login(owner,"owner01",env("HALO_OWNER_CODE"));
        var issued=get(owner,authorize(state));
        assertThat(issued.statusCode()).isEqualTo(303);
        String url=issued.headers().firstValue("location").orElseThrow();
        assertThat(url).startsWith(CALLBACK+"?").contains("code=");
        var accepted=callback(url,state);
        assertThat(accepted.location()).isEqualTo("/uc");
        var principal=accepted.principal();
        assertThat(principal).isNotNull();
        assertThat(principal.getSubject()).isEqualTo(env("HALO_OWNER_SUBJECT"));
        assertThat(principal.getAttribute("preferred_username").toString()).isEqualTo("owner01");
        assertThat(new GenericUserProfileMapper().mapProfile(principal).getUsername()).isEqualTo(principal.getSubject());
        assertThat(callback(url,state).location()).isEqualTo("/login?oauth2_error");
        var fresh=get(owner,authorize(state)).headers().firstValue("location").orElseThrow();
        assertThat(post(owner,"/api/logout","{}").statusCode()).isEqualTo(200);
        assertThat(callback(fresh,state).location()).isEqualTo("/login?oauth2_error");
        System.out.println("PASS native Halo OAuth2 filter, RS256/JWKS, HTTPS, stable profile mapping, ACL, replay, logout revocation");
    }
}

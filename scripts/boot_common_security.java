package egovframework.com.config;

import org.egovframe.boot.security.EgovSecurityConfiguration;
import org.egovframe.boot.security.EgovSecurityProperties;
import org.egovframe.boot.security.userdetails.jdbc.EgovJdbcUserDetailsManager;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.access.hierarchicalroles.RoleHierarchy;
import org.springframework.security.access.hierarchicalroles.RoleHierarchyAuthoritiesMapper;
import org.springframework.security.access.hierarchicalroles.RoleHierarchyImpl;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.ProviderManager;
import org.springframework.security.authentication.dao.DaoAuthenticationProvider;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.crypto.password.PasswordEncoder;

// eGov 5.1's two factories still call constructors removed in Spring Security 7.
@Configuration(proxyBeanMethods = false)
@EnableWebSecurity
@EnableConfigurationProperties(EgovSecurityProperties.class)
public class LoginSecurityConfiguration extends EgovSecurityConfiguration {
    public LoginSecurityConfiguration(EgovSecurityProperties properties) {
        super(properties);
    }

    @Override
    @Bean
    public RoleHierarchy roleHierarchy(@Qualifier("hierarchyStrings") ObjectProvider<String> hierarchyStrings) {
        return RoleHierarchyImpl.fromHierarchy(hierarchyStrings.getObject());
    }

    @Override
    @Bean
    public AuthenticationManager authenticationManager(EgovJdbcUserDetailsManager users,
            @Qualifier("passwordEncoder") PasswordEncoder encoder, RoleHierarchy hierarchy) {
        DaoAuthenticationProvider provider = new DaoAuthenticationProvider(users);
        provider.setPasswordEncoder(encoder);
        provider.setAuthoritiesMapper(new RoleHierarchyAuthoritiesMapper(hierarchy));
        return new ProviderManager(provider);
    }
}

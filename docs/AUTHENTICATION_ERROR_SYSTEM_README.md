# Système d'Erreurs d'Authentification - Shuttrly

## Vue d'ensemble

Ce document décrit le nouveau système d'erreurs d'authentification implémenté dans Shuttrly, qui remplace l'ancien système de messages d'erreur génériques par un système structuré et cohérent.

## Architecture

### 1. **API Django** (`shuttrly/users/api/errors.py`)

Le système d'erreurs côté serveur est centralisé dans le fichier `errors.py` et fournit :

- **Codes d'erreur standardisés** : Chaque erreur a un code unique (ex: `AUTH_001`)
- **Messages utilisateur** : Messages clairs et actionnables pour l'utilisateur final
- **Réponses structurées** : Format JSON cohérent pour toutes les erreurs d'authentification
- **Codes HTTP appropriés** : Chaque type d'erreur renvoie le bon code de statut HTTP

#### Structure de réponse d'erreur

```json
{
  "success": false,
  "error": {
    "code": "AUTH_001",
    "message": "Invalid email/username or password. Please check your credentials and try again.",
    "type": "authentication_error",
    "details": {
      "identifier": "test@example.com"
    }
  }
}
```

#### Codes d'erreur disponibles

| Code | Type | Description |
|------|------|-------------|
| `AUTH_001` | Login | Identifiants invalides |
| `AUTH_002` | Login | Utilisateur non trouvé |
| `AUTH_003` | Login | Compte verrouillé |
| `AUTH_004` | Login | Email non vérifié |
| `AUTH_005` | Login | Trop de tentatives |
| `AUTH_101` | Registration | Email déjà existant |
| `AUTH_102` | Registration | Nom d'utilisateur déjà pris |
| `AUTH_103` | Registration | Format de nom d'utilisateur invalide |
| `AUTH_104` | Registration | Format de mot de passe invalide |
| `AUTH_105` | Registration | Mots de passe ne correspondent pas |
| `AUTH_106` | Registration | Restriction d'âge |
| `AUTH_107` | Registration | Code de vérification expiré |
| `AUTH_108` | Registration | Code de vérification invalide |
| `AUTH_201` | 2FA | 2FA requis |
| `AUTH_202` | 2FA | Code 2FA invalide |
| `AUTH_203` | 2FA | Code 2FA expiré |
| `AUTH_204` | 2FA | Méthode 2FA non disponible |
| `AUTH_301` | General | Erreur de validation |
| `AUTH_302` | General | Erreur serveur |
| `AUTH_303` | General | Erreur réseau |
| `AUTH_304` | General | Session expirée |

### 2. **Client Swift** (`ShuttrlyAppSwift/ShuttrlyApp/`)

#### Modèles d'erreur

- **`AuthErrorConstants.swift`** : Constantes et énumérations pour les types d'erreurs
- **`AuthError.swift`** : Modèle de données structuré pour les erreurs d'authentification

#### Composants d'affichage

- **`AuthErrorView.swift`** : Composant complet avec icônes, boutons d'action et conseils
- **`SimpleErrorView.swift`** : Version simplifiée pour les cas basiques

#### Intégration dans les services

- **`AuthService.swift`** : Utilise le nouveau système d'erreurs structuré
- **`RegistrationService.swift`** : Gestion des erreurs d'enregistrement
- **`TwoFAService.swift`** : Gestion des erreurs 2FA

## Utilisation

### Côté API Django

```python
from users.api.errors import AuthErrorResponse

# Erreur d'identifiants invalides
return AuthErrorResponse.invalid_credentials()

# Erreur d'utilisateur non trouvé
return AuthErrorResponse.user_not_found("test@example.com")

# Erreur de validation
return AuthErrorResponse.validation_error(serializer.errors)
```

### Côté Client Swift

#### Création d'erreurs

```swift
// Erreur d'identifiants invalides
let error = AuthError.invalidCredentials()

// Erreur d'utilisateur non trouvé
let error = AuthError.userNotFound(identifier: "test@example.com")

// Erreur de serveur avec détails
let error = AuthError.serverError(details: [
    "error": AnyCodable("Database connection failed")
])
```

#### Affichage des erreurs

```swift
// Composant complet avec actions
AuthErrorView(
    error: authError,
    onDismiss: { /* Fermer l'erreur */ },
    onRetry: { /* Réessayer */ }
)

// Composant simplifié
SimpleErrorView(
    message: "Invalid credentials",
    errorType: .login,
    onDismiss: { /* Fermer */ }
)
```

## Avantages du nouveau système

### 1. **Cohérence**
- Format d'erreur uniforme entre l'API et le client
- Codes d'erreur standardisés et documentés
- Messages utilisateur cohérents

### 2. **Maintenabilité**
- Centralisation de la logique d'erreurs
- Facilité d'ajout de nouveaux types d'erreurs
- Séparation claire entre logique métier et présentation

### 3. **Expérience utilisateur**
- Messages d'erreur clairs et actionnables
- Conseils contextuels pour résoudre les problèmes
- Boutons d'action appropriés selon le type d'erreur

### 4. **Débogage**
- Codes d'erreur uniques pour identifier rapidement les problèmes
- Détails d'erreur structurés pour le support technique
- Traçabilité des erreurs côté client et serveur

## Migration depuis l'ancien système

### 1. **API Django**
- Remplacer les `Response` d'erreur par `AuthErrorResponse`
- Utiliser les méthodes appropriées selon le type d'erreur
- Mettre à jour les sérialiseurs pour utiliser le nouveau système

### 2. **Client Swift**
- Remplacer `errorMessage: String?` par `authError: AuthError?`
- Utiliser `AuthErrorView` au lieu de `ErrorView`
- Mettre à jour les services pour créer des erreurs structurées

### 3. **Vues SwiftUI**
- Remplacer l'affichage des messages d'erreur simples
- Intégrer les nouveaux composants d'erreur
- Ajouter les callbacks d'action appropriés

## Tests et démonstration

### Vue de démonstration
`LoginErrorDemoView.swift` permet de tester tous les types d'erreurs et leur affichage.

### Tests unitaires
Les modèles et composants incluent des previews SwiftUI pour validation visuelle.

## Évolutions futures

### 1. **Internationalisation**
- Support des messages d'erreur en plusieurs langues
- Intégration avec `Localizable.strings`

### 2. **Analytics**
- Traçage des erreurs pour améliorer l'expérience utilisateur
- Métriques de performance et de résolution

### 3. **Système d'aide**
- Intégration avec une base de connaissances
- Suggestions contextuelles plus avancées

### 4. **Gestion des erreurs en cascade**
- Support des erreurs multiples
- Priorisation des erreurs critiques

## Support et maintenance

### Ajout d'un nouveau type d'erreur

1. **API Django** : Ajouter le code et message dans `AuthErrorCode` et `AuthErrorMessage`
2. **Client Swift** : Ajouter la méthode factory dans `AuthError`
3. **Tests** : Mettre à jour la vue de démonstration

### Modification d'un message d'erreur

1. **API Django** : Modifier le message dans `AuthErrorMessage`
2. **Client Swift** : Le changement se propage automatiquement

## Conclusion

Le nouveau système d'erreurs d'authentification améliore significativement la qualité du code, l'expérience utilisateur et la maintenabilité de l'application Shuttrly. Il fournit une base solide pour la gestion des erreurs et peut être étendu à d'autres domaines de l'application.

/// Authenticated user DTO matching backend UserOut.
class UserModel {
  const UserModel({
    required this.id,
    required this.email,
    required this.username,
    required this.role,
    required this.isActive,
    required this.mustChangePassword,
    required this.timezone,
    this.lastLoginAt,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String email;
  final String username;
  final String role; // 'admin' | 'user'
  final bool isActive;
  final bool mustChangePassword;
  final String timezone;
  final DateTime? lastLoginAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isAdmin => role == 'admin';

  UserModel copyWith({
    String? role,
    bool? isActive,
    bool? mustChangePassword,
    String? timezone,
  }) {
    return UserModel(
      id: id,
      email: email,
      username: username,
      role: role ?? this.role,
      isActive: isActive ?? this.isActive,
      mustChangePassword: mustChangePassword ?? this.mustChangePassword,
      timezone: timezone ?? this.timezone,
      lastLoginAt: lastLoginAt,
      createdAt: createdAt,
      updatedAt: updatedAt,
    );
  }

  factory UserModel.fromJson(Map<String, dynamic> json) {
    return UserModel(
      id: json['id']?.toString() ?? '',
      email: json['email']?.toString() ?? '',
      username: json['username']?.toString() ?? '',
      role: json['role']?.toString() ?? 'user',
      isActive: json['is_active'] as bool? ?? true,
      mustChangePassword: json['must_change_password'] as bool? ?? false,
      timezone: json['timezone']?.toString() ?? 'UTC',
      lastLoginAt: json['last_login_at'] != null
          ? DateTime.tryParse(json['last_login_at'].toString())
          : null,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}

/// Matching backend SetupStatusOut.
class SetupStatus {
  const SetupStatus({
    required this.needsSetup,
    required this.allowRegistration,
  });

  final bool needsSetup;
  final bool allowRegistration;

  factory SetupStatus.fromJson(Map<String, dynamic> json) {
    return SetupStatus(
      needsSetup: json['needs_setup'] as bool? ?? false,
      allowRegistration: json['allow_registration'] as bool? ?? false,
    );
  }
}

/// Matching backend TokenResponse.
class TokenResponse {
  const TokenResponse({
    required this.accessToken,
    required this.refreshToken,
    required this.tokenType,
    required this.expiresIn,
    required this.user,
  });

  final String accessToken;
  final String refreshToken;
  final String tokenType;
  final int expiresIn;
  final UserModel user;

  factory TokenResponse.fromJson(Map<String, dynamic> json) {
    return TokenResponse(
      accessToken: json['access_token']?.toString() ?? '',
      refreshToken: json['refresh_token']?.toString() ?? '',
      tokenType: json['token_type']?.toString() ?? 'bearer',
      expiresIn: (json['expires_in'] as num?)?.toInt() ?? 900,
      user: UserModel.fromJson(
        Map<String, dynamic>.from(json['user'] as Map? ?? const {}),
      ),
    );
  }
}

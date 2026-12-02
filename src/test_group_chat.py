from database import (
    login_user,
    create_group,
    join_group,
    get_user_groups,
    save_group_message,
    get_group_messages
)


success, user1 = login_user(
    "menna@test.com",
    "Mimo12345"
)

if not success:
    print("Login failed:", user1)
    exit()

success, user2 = login_user(
    "testuser@mimo.com",
    "Mimo12345"
)

if not success:
    print("Second user login failed:", user2)
    exit()

print("Both users logged in successfully!")




success, group = create_group(
    user1["user_id"],
    "Mimo Developers"
)

if not success:
    print("Group creation failed:", group)
    exit()

group_id = group["group_id"]

print("\nGroup created successfully!")
print("Group ID:", group_id)
print("Group Name:", group["group_name"])




success, result = join_group(
    user2["user_id"],
    group_id
)

print("\nJoin Group:", result)




success, groups = get_user_groups(user1["user_id"])

print("\nMenna's Groups:")

if success:
    for item in groups:
        print(item)




success, result = save_group_message(
    user1["user_id"],
    group_id,
    "Hello everyone! Welcome to Mimo Developers."
)

print("\nSave Message:", result)


success, result = save_group_message(
    user2["user_id"],
    group_id,
    "Thank you! Happy to be here."
)

print("Save Reply:", result)


success, messages = get_group_messages(
    user1["user_id"],
    group_id
)

print("\n========== GROUP MESSAGE HISTORY ==========")

if success:
    for message in messages:
        print(
            f"\n{message['sender']}: "
            f"{message['message']}"
        )
        print("Time:", message["sent_at"])

else:
    print("Error:", messages)

print("\n========== TEST COMPLETED ==========")
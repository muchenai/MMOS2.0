import { Avatar } from "antd";

type PersonAvatarProps = {
  name: string;
  src?: string | null;
  size?: number;
};

export function PersonAvatar({ name, src, size = 32 }: PersonAvatarProps) {
  const initial = Array.from(name.trim())[0] ?? "人";
  return (
    <Avatar aria-hidden className="erp-person-avatar" size={size} src={src ?? undefined} alt="">
      {initial}
    </Avatar>
  );
}

import { Alert, Avatar, Form, Select } from 'antd';
import { BankOutlined, UserOutlined } from '@ant-design/icons';
import { joinList } from '../i18n/runtime';
import type { Character } from '../types';
import { MAX_SCENE_CHARACTERS } from '../utils/portrait';

interface PictureCastSelectProps {
  characters: Character[];
  value: string[];
  onChange: (ids: string[]) => void;
  disabled?: boolean;
}

/** Form field: who and what place a scene or a cover shows. */
export const PictureCastSelect: React.FC<PictureCastSelectProps> = ({ characters, value, onChange, disabled }) => {
  const withoutPicture = characters.filter(item => value.includes(item.id) && !item.avatar_url?.startsWith('/api/'));
  return (
    <>
      <Form.Item
        label={`画面中的角色和组织（最多 ${MAX_SCENE_CHARACTERS} 个）`}
        extra="角色会保持各自图像中的面部、发型和服装，组织的图像用作场所。画风在角色页面设置。"
      >
        <Select
          mode="multiple"
          value={value}
          disabled={disabled}
          maxCount={MAX_SCENE_CHARACTERS}
          optionFilterProp="label"
          onChange={onChange}
          options={characters.map(item => ({ value: item.id, label: item.name }))}
          optionRender={option => {
            const item = characters.find(character => character.id === option.value);
            return (
              <>
                <Avatar
                  size={24}
                  shape="square"
                  src={item?.avatar_url || undefined}
                  icon={item?.is_organization ? <BankOutlined /> : <UserOutlined />}
                /> {option.label}
              </>
            );
          }}
        />
      </Form.Item>
      {withoutPicture.length > 0 && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={`${joinList(withoutPicture.map(item => item.name))} 还没有在应用中保存的图像，只能按文字资料绘制，每次的长相可能不同。建议先在角色页面绘制图像。`}
        />
      )}
    </>
  );
};
